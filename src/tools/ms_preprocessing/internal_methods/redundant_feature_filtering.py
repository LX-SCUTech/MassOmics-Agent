# mypy: ignore-errors
# 遗留重债文件限流（历史遗留大文件，不参与类型检查）。冗余特征过滤与注释：CAMERA/RAMClust/mzAnnotation。
#
# 冗余特征过滤在代谢组学流程中的位置:
#   分析管道: 数据转换(.raw → .mzML) → 峰检测 → 保留时间对齐 → 峰分组 →
#             [冗余特征过滤] → 缺失峰填充 → 统计分析 → 生物学解释
#
# 三种冗余特征过滤工具的核心定位:
#   CAMERA:     LC-MS 峰注释与假信号识别 — 同位素、加合物、源内碎片标注，
#              将属于同一代谢物的多个特征归入"假谱图(pseudospectra)"
#   RAMClust:   基于分析行为相似性的特征聚类 — 利用保留时间和
#              跨样本强度相关性将同一化合物的多重信号聚合为一个谱图
#   mzAnnotation: 高分辨质谱 m/z 推定注释 — 基于精确质量计算，
#              提供加合物/同位素/转化产物的正向与反向 m/z 匹配
#
# 三种工具的互补关系:
#   CAMERA 关注色谱维度的共流出行为 + 质谱维度的加合物规则
#   RAMClust 关注跨样本的相关性模式 + 层次聚类
#   mzAnnotation 关注精确质量的正向计算与反向推定

import glob
import os
import re
import shutil
import subprocess
import tempfile
import time
from collections import defaultdict
from typing import Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

# 科学计算依赖
from scipy.cluster.hierarchy import fcluster, linkage

from src.table_contracts import normalize_feature_table, read_table
from src.tools._shared import _get_rscript, _r_libpaths_prefix

# ═══════════════════════════════════════════════════════════════════════════════
# 加合物记法归一化 / 准分子离子 / 源内产物判定 — 三个工具共用
# ═══════════════════════════════════════════════════════════════════════════════

_QUASI_ADDUCT_MARKS = ("[M+H]", "[M-H]", "[M+Na]", "[M+NH4]")
_IPS_ADDUCT_RE = re.compile(r"^\[[23]M|H-H2O|H-NH3|H-FA")
# 单分子中性丢失源内产物（[M+H-X]+）专用判定：pair-ips 冗余规则只对这类触发。
# 多聚体（[2M/[3M）不作为 pair 触发条件——特征总会有 2M 假设（把自身当作另一
# 分子的二聚体），在 0.1 Da 中性质量桶内易与其他特征的多聚体假设虚假配对，
# 若也作为触发条件会把主分子离子误标为冗余（见 T1.7 探针 F1 [M+H]+ 案例）。
_IPS_NEUTRAL_LOSS_RE = re.compile(r"H-H2O|H-NH3|H-FA")


def _normalize_adduct_notation(name: str) -> str:
    """归一化加合物记法：`[M+H]1+` → `[M+H]+`、`[M-H]1-` → `[M-H]-`；
    电荷数 >1 保留原样（`[M+2H]2+`、`[M-3H]3-`）。

    官方 mzAnnotation relationshipCalculator/adduct_rules() 输出 `[M+H]1+`
    形式（`1` 为电荷数绝对值），契约输出的 adduct 列统一为无电荷数字记法。
    对不含电荷后缀的字符串（如 `"M"`、`"[M+H]+ + [13C]"` 的末段）原样返回。
    """
    if not name:
        return name
    return re.sub(r"(?<=\])1([+-])", r"\1", name)


def _official_adduct_notation(name: str) -> str:
    """转为 mzAnnotation 官方电荷记法：`[M+H]+` → `[M+H]1+`。"""
    if not name:
        return name
    return re.sub(r"(?<=\])([+-])$", r"1\1", name)


def _is_quasi_adduct(name: str) -> bool:
    """是否为准分子离子（宽匹配，镜像 R 路径子串判定 [M+H]/[M-H]/[M+Na]/[M+NH4]）。"""
    return any(q in name for q in _QUASI_ADDUCT_MARKS)


def _is_ips_adduct(name: str) -> bool:
    """是否为源内产物（镜像 R 路径 regex：`[2M/[3M` 二聚体，或 H-H2O/H-NH3/H-FA 中性丢失）。"""
    return bool(_IPS_ADDUCT_RE.search(name))


def _is_ips_neutral_loss_adduct(name: str) -> bool:
    """是否为单分子中性丢失源内产物（H-H2O/H-NH3/H-FA）——pair-ips 规则专用。"""
    return bool(_IPS_NEUTRAL_LOSS_RE.search(name))


def _mzannotation_oidscore(name: str) -> float:
    """项目内 mzAnnotation 加合物排序分，供 R/Python 两条路径共用。"""
    normalized = _normalize_adduct_notation(name)
    if "[M+H]" in normalized or "[M-H]" in normalized:
        return 1.0
    if "[M+Na]" in normalized or "[M+FA" in normalized:
        return 0.9
    if "NH4" in normalized or "Cl" in normalized:
        return 0.8
    if "M]" in normalized and "2M" in normalized:
        return 0.6
    if "M-" in normalized:
        return 0.5
    return 0.4


# ═══════════════════════════════════════════════════════════════════════════════
# R 引擎调度辅助 — 三个冗余特征过滤工具共享的 R/Python 双引擎调度
# ═══════════════════════════════════════════════════════════════════════════════

_R_PKG_CACHE: Dict[str, bool] = {}


def _r_pkg_available(pkg: str) -> bool:
    """探测 R 包是否可用（结果缓存到模块级 _R_PKG_CACHE）。

    探测表达式显式追加 .libPaths(c("<R_LIBS_USER 或默认 rlib_B>", .libPaths()))，
    与生成的真实 R 脚本顶部一致（参照 src/tools/step7_batch_effect_correction.py
    _r_available 先例），避免在未 source doc/01/env_B.sh 的进程里（MCP server
    独立启动、CI）因 R_LIBS_USER 缺失而误报不可用 → engine="auto" 静默回退
    python、engine="r" 抛 RuntimeError。若 lib 目录不存在则跳过追加（R 会 warning
    但继续）。
    """
    if pkg in _R_PKG_CACHE:
        return _R_PKG_CACHE[pkg]
    lib_prefix = _r_libpaths_prefix()
    expr = f'{lib_prefix}; cat(as.integer(requireNamespace("{pkg}", quietly=TRUE)))'
    try:
        proc = subprocess.run(
            [_get_rscript(), "-e", expr],
            capture_output=True,
            text=True,
            timeout=120,
        )
        available = "1" in proc.stdout
    except Exception:
        available = False
    _R_PKG_CACHE[pkg] = available
    return available


def _resolve_engine(impl_name: str, engine: str) -> str:
    """根据 engine 参数与 R 包可用性解析实际执行引擎。

    Returns
    -------
    str
        "r" 或 "python"。
    """
    if engine == "python":
        return "python"
    if engine == "r":
        if not _r_pkg_available(impl_name):
            raise RuntimeError(
                f"engine='r' 但 R 包 {impl_name} 不可用，无法调用 {impl_name}"
            )
        return "r"
    if engine == "auto":
        return "r" if _r_pkg_available(impl_name) else "python"
    raise ValueError(f"engine 参数非法: {engine!r}（可选值: 'auto' | 'r' | 'python'）")


def _run_rscript(r_script: str, *cli_args: str) -> subprocess.CompletedProcess:
    """将 R 脚本写入临时文件并执行；失败抛 RuntimeError（含 stderr 末尾 3000 字符）。"""
    tmp = tempfile.NamedTemporaryFile(suffix=".R", delete=False)
    try:
        tmp.write(r_script.encode("utf-8"))
        tmp.close()
        proc = subprocess.run(
            [_get_rscript(), tmp.name, *cli_args],
            capture_output=True,
            text=True,
            timeout=3600,
        )
        if proc.returncode != 0:
            raise RuntimeError(
                f"R 脚本执行失败 (returncode={proc.returncode})\n"
                f"stderr 末尾:\n{proc.stderr[-3000:]}"
            )
        return proc
    finally:
        os.remove(tmp.name)


def _find_raw_mzml_dir(input_dir: str) -> Optional[str]:
    """定位真实 mzML 目录（占位：后续步骤实现向 run 根上溯定位 mzML）。"""
    return None


# ═══════════════════════════════════════════════════════════════════════════════
# 电离模式归一化 — 三个冗余特征过滤工具共用
# ═══════════════════════════════════════════════════════════════════════════════
#
# 背景（run_20260916_161223）：计划把 polarity 写成 "POS"，而 CAMERA 的 R 侧
# findAdducts() 只认 "positive"/"negative"，直接报
#   polarity mode unknown, please choose between positive and negative.
# 导致该阶段失败、下游 4 个阶段因 artifact 链断裂而全部跳过。Python 回退实现与
# mzAnnotation 的 R 脚本更危险：非 "positive" 会静默走负离子分支，不报错但结果错。
#
# 设计：归一化只在各工具的**实现入口**做一次，内部 9 处 `polarity == "positive"`
# 比较与 R 脚本拼接全部无需改动；无法归一化的值直接抛 ValueError（不静默回退默认
# 值——静默回退会把"LLM 写错参数值"掩盖成"结果看似正常但换了电离模式"）。
_POLARITY_CANONICAL = ("positive", "negative")
_POLARITY_ALIASES = {
    "positive": "positive", "pos": "positive", "+": "positive",
    "esi+": "positive", "正离子": "positive",
    "negative": "negative", "neg": "negative", "-": "negative",
    "esi-": "negative", "负离子": "negative",
}


def _normalize_polarity(polarity) -> str:
    """把电离模式写法归一化为 'positive' / 'negative'。

    匹配大小写不敏感、允许首尾空白：
        positive / POS / Pos / pos / + / esi+ / 正离子  → "positive"
        negative / NEG / Neg / neg / - / esi- / 负离子  → "negative"

    无法归一时抛 ValueError（含原值与允许值），不静默回退。
    """
    if not isinstance(polarity, str):
        raise ValueError(
            f"参数 'polarity' 非法: {polarity!r}（要求字符串，允许值: "
            f"{list(_POLARITY_CANONICAL)}；接受别名 POS/NEG/pos/neg/+/−/esi±）"
        )
    canonical = _POLARITY_ALIASES.get(polarity.strip().lower())
    if canonical is None:
        raise ValueError(
            f"参数 'polarity' 非法: {polarity!r}（允许值: {list(_POLARITY_CANONICAL)}；"
            f"接受别名: POS/POSITIVE/+/esi+ ↔ positive，NEG/NEGATIVE/-/esi- ↔ negative）"
        )
    return canonical


def _validate_step3_params(tool: str, kwargs: dict) -> None:
    """
    校验冗余特征过滤工具（CAMERA / RAMClustR / mzAnnotation）的显式传入参数。

    仅校验 kwargs 中显式给出的 key（未给出的参数使用安全默认值，不校验）。
    任一参数非法时抛 ValueError；全部合法时正常返回（None）。

    规则按本文件现有 Python 移植实现的 docstring 与实际用法对齐（部分参数
    与官方 R 包存在差异，见具体规则描述：sr / deep_split / collapse_method /
    normalize_method / min_oidscore）。
    """

    def _is_int_like(v) -> bool:
        return isinstance(v, (int, np.integer)) and not isinstance(v, bool)

    def _is_num(v) -> bool:
        return isinstance(v, (int, float, np.integer, np.floating)) and not isinstance(v, bool)

    def _in_01(v) -> bool:
        return _is_num(v) and 0 <= v <= 1

    def _valid_charge_range(v) -> bool:
        if isinstance(v, (str, bytes)) or not hasattr(v, "__len__"):
            return False
        if len(v) != 2:
            return False
        lo, hi = v
        return _is_int_like(lo) and _is_int_like(hi) and lo <= hi

    # 每个工具的参数校验规则: key -> (校验函数, 错误描述)
    rules = {
        "CAMERA": {
            "polarity": (lambda v: v in _POLARITY_CANONICAL,
                         "枚举: 'positive' | 'negative'（调用入口 _normalize_polarity 已先做别名归一化）"),
            "ppm": (lambda v: _is_num(v) and v > 0, "正数"),
            "mzabs": (lambda v: _is_num(v) and v >= 0, "非负数"),
            "perfwhm": (lambda v: _is_num(v) and v > 0, "正数（官方一般 >= 0.5）"),
            "sigma": (lambda v: _is_num(v) and v > 0, "正数"),
            "maxcharge": (lambda v: _is_int_like(v) and 1 <= v <= 3, "1~3 的整数"),
            "maxiso": (lambda v: _is_int_like(v) and v >= 1, ">= 1 的整数"),
            "cor_eic_th": (_in_01, "0~1 的浮点数"),
            "max_peaks_per_pcgroup": (lambda v: _is_int_like(v) and v >= 1, ">= 1 的整数"),
            "filter_by_ips": (lambda v: isinstance(v, bool), "bool (True/False)"),
        },
        "RAMClustR": {
            "st": (lambda v: _is_num(v) and v > 0, "正数"),
            "sr": (_in_01, "0~1 的权重（本移植 docstring: 相关性权重）"),
            "maxt": (lambda v: _is_num(v) and v >= 0, "非负数"),
            "deep_split": (lambda v: _is_int_like(v) and 0 <= v <= 4, "0~4 的整数（动态树切割深度）"),
            "min_module_size": (lambda v: _is_int_like(v) and v >= 2, ">= 2 的整数"),
            "blocksize": (lambda v: _is_int_like(v) and v >= 1, ">= 1 的整数"),
            "collapse_method": (lambda v: v in ("max", "sum", "mean", "median", "apex"),
                                "枚举: 'max' | 'sum' | 'mean' | 'median' | 'apex'"),
            "cor_method": (lambda v: v in ("pearson", "spearman"), "枚举: 'pearson' | 'spearman'"),
            "linkage_method": (lambda v: v in ("complete", "single", "average", "ward"),
                               "枚举: 'complete' | 'single' | 'average' | 'ward'"),
            "normalize_method": (lambda v: v in ("none", "TIC", "quantile"),
                                 "枚举: 'none' | 'TIC' | 'quantile'"),
        },
        "mzAnnotation": {
            "polarity": (lambda v: v in _POLARITY_CANONICAL,
                         "枚举: 'positive' | 'negative'（调用入口 _normalize_polarity 已先做别名归一化）"),
            "ppm": (lambda v: _is_num(v) and v > 0, "正数"),
            "mzabs": (lambda v: _is_num(v) and v >= 0, "非负数"),
            "max_annotations_per_feature": (lambda v: _is_int_like(v) and v >= 1, ">= 1 的整数"),
            "include_isotopes": (lambda v: isinstance(v, bool), "bool (True/False)"),
            "min_oidscore": (_in_01, "0~1 的 oidscore（本移植使用 0~1 标度）"),
            "charge_range": (_valid_charge_range, "由 2 个整数组成的 list/tuple，且 lo <= hi"),
        },
    }

    if tool not in rules:
        raise ValueError(
            f"未知工具: {tool!r}（可选: 'CAMERA' | 'RAMClustR' | 'mzAnnotation'）"
        )

    for key, (check, desc) in rules[tool].items():
        if key in kwargs:
            value = kwargs[key]
            if not check(value):
                raise ValueError(f"{tool} 参数 {key!r} 非法: {value!r}（要求: {desc}）")


# ═══════════════════════════════════════════════════════════════════════════════
# 通用辅助函数 — 供三个冗余特征过滤工具共享使用
# ═══════════════════════════════════════════════════════════════════════════════

def _parse_peak_table_csv(csv_path: str) -> pd.DataFrame:
    """
    解析标准峰表 CSV 文件。

    支持的列名（自动识别）:
        feature_id, mz, rt, intensity, area, sn, sample
        以及 m/z 的常见变体: mz, m/z, mass, precursor_mz

    Parameters
    ----------
    csv_path : str
        峰表 CSV 文件路径。

    Returns
    -------
    pd.DataFrame
        标准化的峰表，至少包含 mz, rt, intensity 列。
    """
    df = read_table(csv_path)
    # Per-run peak tables may not carry a persistent producer ID.
    id_aliases = {"feature_id", "featureid", "id", "feature", "peak_id", "row id", "row_id"}
    if not any(str(c).strip().lower() in id_aliases for c in df.columns):
        df["feature_id"] = [f"F_{i + 1:05d}" for i in range(len(df))]
    df, sample_cols = normalize_feature_table(df, require_samples=False)
    df = df.rename(columns={"rt_med": "rt"})
    columns = {str(c).strip().lower().replace(" ", "_"): c for c in df.columns}
    intensity_col = next((columns[c] for c in (
        "intensity", "into", "int", "max_intensity", "peak_height", "height",
        "area", "peak_area", "auc",
    ) if c in columns), None)
    if intensity_col is not None:
        df["intensity"] = pd.to_numeric(df[intensity_col], errors="raise")
    elif sample_cols:
        df["intensity"] = df[sample_cols].mean(axis=1)
    else:
        raise ValueError(f"峰表缺少 intensity/area 或样本定量列: {csv_path}")
    df.attrs["sample_columns"] = sample_cols
    return df


def _load_peak_tables_from_dir(
    input_dir: str, file_pattern: str = "*.csv"
) -> Dict[str, pd.DataFrame]:
    """
    从目录加载峰表文件，自动检测并处理两种格式：

    1. 合并特征表格式 (XCMS 输出): 单个 CSV，列包含 feature_id, mz, rt
       及多个样本强度列 → 自动拆分为每个样本一张表
    2. 单样本峰表格式: 每个样本一个 CSV，列包含 mz, rt, intensity

    Parameters
    ----------
    input_dir : str
        包含峰表 CSV 文件的目录。
    file_pattern : str
        文件匹配模式。

    Returns
    -------
    dict: {sample_name: DataFrame}，每个 DataFrame 包含 mz, rt, intensity 列
    """
    if not os.path.isdir(input_dir):
        raise FileNotFoundError(f"输入目录不存在: {input_dir}")

    csv_files = sorted(glob.glob(os.path.join(input_dir, file_pattern)))
    # OpenMS keeps its native multi-section export beside a plain CSV view.
    csv_files = [p for p in csv_files if not os.path.isfile(
        os.path.splitext(p)[0] + "_feature_table.csv"
    )]
    if os.path.join(input_dir, "feature_table_openms.csv") in csv_files:
        csv_files = [p for p in csv_files if os.path.basename(p) != "feature_table.csv"]
    if not csv_files:
        raise FileNotFoundError(f"在 {input_dir} 中未找到匹配 {file_pattern} 的文件")

    tables = {}
    for f in csv_files:
        sample_name = os.path.splitext(os.path.basename(f))[0]
        # 移除常见的后缀
        for suffix in ["_peak_table", "_peaks", "_pitracer_peaks", "_tracmass_peaks",
                        "_peakonly_peaks", "_features", "_feature_table"]:
            if sample_name.endswith(suffix):
                sample_name = sample_name[:-len(suffix)]
                break

        parsed = _parse_peak_table_csv(f)

        # 检测是否为合并特征表格式（XCMS 输出）：
        # 合并表除 feature_id, mz, rt 外还有多个样本强度列
        extra_cols = parsed.attrs["sample_columns"]

        if extra_cols:
            # 合并特征表 → 拆分为每样本一张表
            print(f"  检测到合并特征表格式，拆分为 {len(extra_cols)} 个样本...")
            for col in extra_cols:
                passthrough_cols = [
                    c for c in ("mzmin", "mzmax", "rtmin", "rtmax", "npeaks")
                    if c in parsed.columns
                ]
                sample_df = parsed[["feature_id", "mz", "rt", *passthrough_cols]].copy()
                sample_df["intensity"] = pd.to_numeric(parsed[col], errors="coerce").fillna(0)
                # 清理样本名：去掉 .mzML 等后缀
                clean_name = col
                for sfx in [".mzML", ".mzXML", ".raw", ".cdf"]:
                    if clean_name.endswith(sfx):
                        clean_name = clean_name[:-len(sfx)]
                        break
                if clean_name in tables:
                    raise ValueError(f"重复样本名 {clean_name!r}；请先对齐不同运行的特征")
                tables[clean_name] = sample_df
        else:
            sample_column = next((c for c in ("sample", "sample_name", "sample_id") if c in parsed.columns), None)
            if sample_column and (parsed[sample_column].isna().any() or parsed[sample_column].astype(str).str.strip().eq("").any()):
                raise ValueError("逐样本长表存在空样本名")
            groups = parsed.groupby(sample_column, sort=False) if sample_column else [(sample_name, parsed)]
            for identity, peaks in groups:
                identity = str(identity)
                if identity in tables:
                    raise ValueError(f"重复样本名 {identity!r}，无法唯一确定来源")
                if peaks["feature_id"].duplicated().any():
                    raise ValueError(f"样本 {identity!r} 的 feature_id 重复")
                tables[identity] = peaks.reset_index(drop=True)

    return tables


# ═══════════════════════════════════════════════════════════════════════════════
# CAMERA — 代谢物谱图注释与冗余特征识别
# ═══════════════════════════════════════════════════════════════════════════════
# 参考: Kuhl, C., Tautenhahn, R., Böttcher, C., Larson, T. R., & Neumann, S.
#       "CAMERA: an integrated strategy for compound spectra extraction and
#       annotation of liquid chromatography/mass spectrometry data sets."
#       Analytical Chemistry, 2012, 84(1), 283–289.
#       https://doi.org/10.1021/ac202450g
#
# 官方文档: https://www.bioconductor.org/packages/release/bioc/html/CAMERA.html
#
# CAMERA 的核心算法:
#   1. 假谱图分组 (groupFWHM) — 基于保留时间窗口将峰聚类为假谱图
#      (pseudospectra)，模拟同一代谢物在 ESI 源中产生的多重信号
#   2. 同位素注释 (findIsotopes) — 在假谱图内识别同位素峰
#      ([M]⁺, [M+1]⁺, [M+2]⁺, …)，基于质量差 (~1.003 Da) 和强度比
#   3. EIC 相关性验证 (groupCorr) — 通过提取离子色谱图(EIC)的
#      Pearson 相关系数验证假谱图内的峰是否真正共流出
#   4. 加合物注释 (findAdducts) — 基于加合物规则表识别常见加合物
#      ([M+H]⁺, [M+Na]⁺, [M+K]⁺, [M-H₂O+H]⁺, [2M+H]⁺, …)
#   5. 中性丢失筛选 (findNeutralLoss) — 检测假谱图内的特定中性丢失
#      (如 -H₂O, -CO₂, -NH₃)
#
# 工作流位置:
#   峰检测 → 峰对齐 → [CAMERA 冗余特征过滤] → 差异分析 → 鉴定
#
# CAMERA 输出中 pcgroup 相同的特征被认为是同一代谢物的不同信号形式，
# 应合并为一个"化合物"进行下游统计分析，避免因信号冗余导致
# 假阳性膨胀（如 100 个特征 → 实际仅 ~45 个化合物）。


# 加合物规则表 — 正离子模式
# 格式: {name: {nmol, charge, massdiff, oidscore, quasi, ips}}
# nmol: 加合物中包含的分子数
# charge: 加合物的电荷数
# massdiff: 与中性分子 [M] 的质量差 (Da)
# oidscore: 加合物的"唯一性评分"（越高越可能是正确注释）
# quasi: 是否为"准分子离子"（准分子离子更可能是正确的前体离子）
# ips: 是否为"源内产物"（源内产物通常需标记为冗余）
# 加合物规则表 — 正离子模式
# T1.7 与 CAMERA 官方规则表对齐（calcRules 默认参数导出，来源为包内
# lists/{ions,neutraladdition,neutralloss}.csv 组合，见 /tmp/t17_camera_rules_full.txt）：
#   - 修复多电荷加合物 massdiff 漏乘电荷数的问题（官方 massdiff 为"总加合物质量"，
#     如 [M+2H]2+ 应为 2.014552 而非 1.007276、[M+H+Na]2+ 应为 23.996494 而非
#     11.998247、[M+2Na]2+ 应为 45.978436 而非 22.989218）。
#   - 中性丢失 massdiff 对齐官方值（H2O=18.0153、NH3=17.02655、CO=27.9949、
#     CO2=43.9898、HCOOH=46.00547，CAMERA 使用近似原子质量）。
#   - 新增官方 nmol=1 加合物填补缺口：[M+3H]3+、[M+H+K]2+、[M+Na+K]2+、[M+2K]2+、
#     [M+2Na-H]+、[M+2K-H]+、[M+H-CO]+。
#   - oidscore 保持本移植 0~1 标度（官方为 0~100 整数"稀有度排序"，直接映射会反转
#     最佳注释选择，故保留 Python 语义）；quasi/ips 保持 Python 语义（官方 ips 为
#     0~1 小数，Python 视源内产物为布尔 True）。这两点与 mzAnnotation 对齐时相同的
#     语义保留决策。
_PRIMARY_ADDUCTS_POS = {
    # 质子化/去质子化类
    "[M+H]+":       {"nmol": 1, "charge": 1, "massdiff": 1.007276,  "oidscore": 1.0, "quasi": True,  "ips": False},
    "[M+NH4]+":     {"nmol": 1, "charge": 1, "massdiff": 18.033826, "oidscore": 0.8, "quasi": False, "ips": False},
    # 碱金属加合物
    "[M+Na]+":      {"nmol": 1, "charge": 1, "massdiff": 22.989218, "oidscore": 0.9, "quasi": False, "ips": False},
    "[M+K]+":       {"nmol": 1, "charge": 1, "massdiff": 38.963158, "oidscore": 0.7, "quasi": False, "ips": False},
    "[M+Li]+":      {"nmol": 1, "charge": 1, "massdiff": 7.015455,  "oidscore": 0.5, "quasi": False, "ips": False},
    # 中性丢失 (源内碎片)
    "[M-H2O+H]+":   {"nmol": 1, "charge": 1, "massdiff": -17.008024, "oidscore": 0.6, "quasi": False, "ips": True},
    "[M-NH3+H]+":   {"nmol": 1, "charge": 1, "massdiff": -16.019274, "oidscore": 0.4, "quasi": False, "ips": True},
    "[M+H-CO]+":    {"nmol": 1, "charge": 1, "massdiff": -26.987624, "oidscore": 0.4, "quasi": False, "ips": True},
    "[M-CO2+H]+":   {"nmol": 1, "charge": 1, "massdiff": -42.982524, "oidscore": 0.3, "quasi": False, "ips": True},
    "[M-HCOOH+H]+": {"nmol": 1, "charge": 1, "massdiff": -44.998194, "oidscore": 0.3, "quasi": False, "ips": True},
    # 多聚体
    "[2M+H]+":      {"nmol": 2, "charge": 1, "massdiff": 1.007276,  "oidscore": 0.6, "quasi": False, "ips": True},
    "[2M+Na]+":     {"nmol": 2, "charge": 1, "massdiff": 22.989218, "oidscore": 0.4, "quasi": False, "ips": True},
    "[2M+NH4]+":    {"nmol": 2, "charge": 1, "massdiff": 18.033826, "oidscore": 0.3, "quasi": False, "ips": True},
    # 双电荷 / 三电荷（官方 calcRules 数值，massdiff 为总加合物质量）
    "[M+2H]2+":     {"nmol": 1, "charge": 2, "massdiff": 2.014552,  "oidscore": 0.8, "quasi": False, "ips": False},
    "[M+3H]3+":     {"nmol": 1, "charge": 3, "massdiff": 3.021828,  "oidscore": 0.5, "quasi": False, "ips": False},
    "[M+H+Na]2+":   {"nmol": 1, "charge": 2, "massdiff": 23.996494, "oidscore": 0.5, "quasi": False, "ips": False},
    "[M+H+K]2+":    {"nmol": 1, "charge": 2, "massdiff": 39.970434, "oidscore": 0.4, "quasi": False, "ips": False},
    "[M+2Na]2+":    {"nmol": 1, "charge": 2, "massdiff": 45.978436, "oidscore": 0.4, "quasi": False, "ips": False},
    "[M+Na+K]2+":   {"nmol": 1, "charge": 2, "massdiff": 61.952376, "oidscore": 0.3, "quasi": False, "ips": False},
    "[M+2K]2+":     {"nmol": 1, "charge": 2, "massdiff": 77.926316, "oidscore": 0.3, "quasi": False, "ips": False},
    # 碱金属取代（-H 替换为金属，官方 calcRules）
    "[M+2Na-H]+":   {"nmol": 1, "charge": 1, "massdiff": 44.971160, "oidscore": 0.3, "quasi": False, "ips": False},
    "[M+2K-H]+":    {"nmol": 1, "charge": 1, "massdiff": 76.919040, "oidscore": 0.3, "quasi": False, "ips": False},
    # 乙腈加合物（非官方扩展，保留原值）
    "[M+CH3CN+H]+": {"nmol": 1, "charge": 1, "massdiff": 42.033823, "oidscore": 0.5, "quasi": False, "ips": False},
    "[M+CH3CN+Na]+":{"nmol": 1, "charge": 1, "massdiff": 64.015765, "oidscore": 0.3, "quasi": False, "ips": False},
}

# 加合物规则表 — 负离子模式
_PRIMARY_ADDUCTS_NEG = {
    "[M-H]-":       {"nmol": 1, "charge": -1, "massdiff": -1.007276,  "oidscore": 1.0, "quasi": True,  "ips": False},
    "[M+Cl]-":      {"nmol": 1, "charge": -1, "massdiff": 34.969402,  "oidscore": 0.8, "quasi": False, "ips": False},
    "[M+Br]-":      {"nmol": 1, "charge": -1, "massdiff": 78.918885,  "oidscore": 0.5, "quasi": False, "ips": False},
    # [M+FA-H]- / [M+TFA-H]- 与官方 [M-H+HCOOH]- / [M-H+CF3COOH]- 同义，数值对齐官方
    "[M+FA-H]-":    {"nmol": 1, "charge": -1, "massdiff": 44.998194,  "oidscore": 0.8, "quasi": False, "ips": False},
    "[M+HAc-H]-":   {"nmol": 1, "charge": -1, "massdiff": 59.013853,  "oidscore": 0.6, "quasi": False, "ips": False},
    "[M+TFA-H]-":   {"nmol": 1, "charge": -1, "massdiff": 112.985588, "oidscore": 0.4, "quasi": False, "ips": False},
    "[M-H2O-H]-":   {"nmol": 1, "charge": -1, "massdiff": -19.022576, "oidscore": 0.5, "quasi": False, "ips": True},
    "[M-CO2-H]-":   {"nmol": 1, "charge": -1, "massdiff": -44.997076, "oidscore": 0.3, "quasi": False, "ips": True},
    "[2M-H]-":      {"nmol": 2, "charge": -1, "massdiff": -1.007276,  "oidscore": 0.5, "quasi": False, "ips": True},
    "[2M+FA-H]-":   {"nmol": 2, "charge": -1, "massdiff": 44.998194,  "oidscore": 0.3, "quasi": False, "ips": True},
    "[2M+Cl]-":     {"nmol": 2, "charge": -1, "massdiff": 34.969402,  "oidscore": 0.3, "quasi": False, "ips": True},
    "[3M-H]-":      {"nmol": 3, "charge": -1, "massdiff": -1.007276,  "oidscore": 0.2, "quasi": False, "ips": True},
    # 双电荷 / 三电荷（官方 calcRules 数值，massdiff 为总加合物质量）
    "[M-2H]2-":     {"nmol": 1, "charge": -2, "massdiff": -2.014552,  "oidscore": 0.6, "quasi": False, "ips": False},
    "[M-3H]3-":     {"nmol": 1, "charge": -3, "massdiff": -3.021828,  "oidscore": 0.4, "quasi": False, "ips": False},
    "[M-H+Cl]2-":   {"nmol": 1, "charge": -2, "massdiff": 33.962126,  "oidscore": 0.4, "quasi": False, "ips": False},
    "[M+2Cl]2-":    {"nmol": 1, "charge": -2, "massdiff": 69.938804,  "oidscore": 0.3, "quasi": False, "ips": False},
    "[M+Na-2H]-":   {"nmol": 1, "charge": -1, "massdiff": 20.974666,  "oidscore": 0.4, "quasi": False, "ips": False},
    "[M+K-2H]-":    {"nmol": 1, "charge": -1, "massdiff": 36.948606,  "oidscore": 0.3, "quasi": False, "ips": False},
}

# 常见中性丢失筛查表
_NEUTRAL_LOSSES = {
    "H2O":   18.010565,
    "NH3":   17.026549,
    "CO":    27.994915,
    "CO2":   43.989829,
    "CH2O":  30.010565,
    "C2H4O": 44.026215,
    "HCOOH": 46.005479,
    "CH3OH": 32.026215,
    "C2H5OH":46.041865,
    "H3PO4": 97.976896,
    "H2SO4": 97.967380,
    "C6H10O5":162.052824,  # 糖苷丢失
    "SO3":   79.956815,
}

# 同位素质量差 (相对于单同位素峰)
_ISOTOPE_MASS_DIFFS = {
    "[M+1]":  1.003355,   # ¹³C 贡献
    "[M+2]":  2.006710,   # ¹³C₂ 或 ³⁴S (1.9958 Da)
    "[M+3]":  3.010065,
    "[M+4]":  4.013420,
}

# CAMERA
def redundant_feature_filtering_camera_impl(
    input_dir: str,
    output_dir: str,
    file_pattern: str = "*.csv",
    polarity: str = "positive",
    ppm: float = 10.0,
    mzabs: float = 0.01,
    perfwhm: float = 0.6,
    cor_eic_th: float = 0.75,
    sigma: float = 6.0,
    maxcharge: int = 3,
    maxiso: int = 4,
    max_peaks_per_pcgroup: int = 50,
    filter_by_ips: bool = True,
    engine: str = "auto",
    raw_dir: Optional[str] = None,
):
    """
    冗余特征过滤 — CAMERA 调度器。

    根据 engine 选择执行引擎:
      - "r"      : 调用 R 版 CAMERA
      - "python" : 调用 Python 回退实现
      - "auto"   : 优先 R，R 包不可用时回退 Python

    Parameters
    ----------
    engine : str, default="auto"
        执行引擎: "auto" | "r" | "python"。
    raw_dir : str, optional
        真实 mzML 目录（供后续 CAMERA 真实 EIC 使用，本步仅透传不实现）。
    """
    eng = _resolve_engine("CAMERA", engine)
    # 归一化电离模式写法（POS/pos/+/esi+ → positive）。必须在入口做一次：
    # 下游 R 脚本按 polarity 取加合物集、Python 回退按 polarity 选规则表，
    # 两条路径都只认规范值（见 _normalize_polarity 的模块级说明）。
    polarity = _normalize_polarity(polarity)
    _validate_step3_params("CAMERA", {
        "polarity": polarity,
        "ppm": ppm,
        "mzabs": mzabs,
        "perfwhm": perfwhm,
        "sigma": sigma,
        "maxcharge": maxcharge,
        "maxiso": maxiso,
        "cor_eic_th": cor_eic_th,
        "max_peaks_per_pcgroup": max_peaks_per_pcgroup,
        "filter_by_ips": filter_by_ips,
    })
    if eng == "r":
        return _camera_r_impl(
            input_dir=input_dir,
            output_dir=output_dir,
            file_pattern=file_pattern,
            polarity=polarity,
            ppm=ppm,
            mzabs=mzabs,
            perfwhm=perfwhm,
            cor_eic_th=cor_eic_th,
            sigma=sigma,
            maxcharge=maxcharge,
            maxiso=maxiso,
            max_peaks_per_pcgroup=max_peaks_per_pcgroup,
            filter_by_ips=filter_by_ips,
        )
    return _camera_python_impl(
        input_dir=input_dir,
        output_dir=output_dir,
        file_pattern=file_pattern,
        polarity=polarity,
        ppm=ppm,
        mzabs=mzabs,
        perfwhm=perfwhm,
        cor_eic_th=cor_eic_th,
        sigma=sigma,
        maxcharge=maxcharge,
        maxiso=maxiso,
        max_peaks_per_pcgroup=max_peaks_per_pcgroup,
        filter_by_ips=filter_by_ips,
    )


def _pearson_corr(v1, v2) -> Optional[float]:
    """计算两个跨样本峰强度序列的 Pearson 相关系数。

    任一序列长度 <2 或方差为 0（含全 0 序列，相关未定义）时返回 None，
    调用方按"不相关"处理。该值是跨样本强度代理，不是真实 EIC 相关性。
    """
    if v1 is None or v2 is None:
        return None
    if len(v1) != len(v2) or len(v1) < 2:
        return None
    if np.std(v1) == 0 or np.std(v2) == 0:
        return None
    return float(np.corrcoef(v1, v2)[0, 1])


def _camera_build_outputs(
    output_dir: str,
    input_dir: str,
    annotated_frames: List[pd.DataFrame],
    sample_stats: Dict[str, dict],
    n_samples: int,
    polarity: str,
    ppm: float,
    mzabs: float,
    perfwhm: float,
    cor_eic_th: float,
    sigma: float,
    t_start: float,
) -> Tuple[int, int]:
    """
    由逐样本注释结果生成 CAMERA 契约输出文件（Python 回退与 R 适配器共用）：
      - all_camera_annotated.csv   合并注释峰表
      - feature_table_filtered.csv 对齐级冗余过滤后的特征表（存在 feature_table.csv 时）
      - camera_summary.txt         统计摘要

    契约文件名与列结构保持与抽取前完全一致，保证下游消费方不受影响。

    Parameters
    ----------
    annotated_frames : list of pd.DataFrame
        每个样本一张已注释峰表，至少含 feature_id, is_redundant, is_ips, isotopes 列。
    sample_stats : dict
        {sample_name: {total_features, pcgroups, redundant_features, ...}}。

    Returns
    -------
    Tuple[int, int]
        (total_features, total_redundant)，供调用方打印完成提示。
    """
    # ============================================
    # 合并输出
    # ============================================
    if annotated_frames:
        merged_df = pd.concat(annotated_frames, ignore_index=True)
        # 记法归一化兜底：adduct 列统一为 [M+H]+ 记法（幂等）
        if "adduct" in merged_df.columns:
            merged_df["adduct"] = merged_df["adduct"].map(_normalize_adduct_notation)
        merged_csv = os.path.join(output_dir, "all_camera_annotated.csv")
        merged_df.to_csv(merged_csv, index=False)
        print(f"\n  ✅ 合并注释峰表: {merged_csv} ({len(merged_df)} 个特征)")

    # ============================================
    # 对齐级聚合：跨样本合并冗余标注 → 过滤特征表
    # ============================================
    # CAMERA 工作在单样本级别（每个特征的 is_redundant 标注可能因样本而异）。
    # 下游工具（Stage 4+）需要对齐级特征表，因此必须将逐样本标注聚合为
    # 对齐级的"该特征是否冗余"判断，并产生过滤后的 feature_table.csv。
    aligned_removed = 0
    if annotated_frames:
        print(f"\n  [对齐级聚合] 将逐样本标注聚合为对齐级冗余判断...")
        agg = merged_df.groupby("feature_id").agg(
            n_samples=("is_redundant", "count"),
            n_redundant=("is_redundant", "sum"),
            n_ips=("is_ips", "sum"),
            isotopes=("isotopes", lambda x: (x.notna() & (x != "") & (x != "-1")).sum()),
        ).reset_index()
        # 多数表决: ≥50% 的样本标记为冗余 → 对齐级判定为冗余
        agg["is_aligned_redundant"] = agg["n_redundant"] >= (agg["n_samples"] * 0.5)
        n_aligned_red = agg["is_aligned_redundant"].sum()
        print(f"  对齐级冗余特征: {n_aligned_red}/{len(agg)} "
              f"({100*n_aligned_red/max(len(agg),1):.1f}%)")

        # 读取原始 XCMS 对齐峰表，移除冗余特征
        xcms_ft = os.path.join(input_dir, "feature_table.csv")
        if os.path.isfile(xcms_ft):
            ft, sample_columns = normalize_feature_table(read_table(xcms_ft), require_samples=False)
            redundant_ids = set(
                agg[agg["is_aligned_redundant"]]["feature_id"]
            )
            # Only a real aligned matrix can be filtered by a cross-sample ID vote.
            # Per-run IDs may be reused and must remain scoped to their sample.
            if sample_columns:
                ft_filtered = ft[~ft["feature_id"].isin(redundant_ids)].copy()
                aligned_removed = len(ft) - len(ft_filtered)
                filtered_csv = os.path.join(output_dir, "feature_table_filtered.csv")
                ft_filtered.to_csv(filtered_csv, index=False)
                from src.measurement_provenance import write_measurement_provenance

                write_measurement_provenance(
                    ft_filtered, sample_columns, output_dir, source_path=filtered_csv,
                    parent_dir=input_dir, kind="statistics_input",
                    operations={"operation": "camera_redundancy_row_filter",
                                "removed_feature_count": aligned_removed,
                                "quantity": "unchanged upstream measurement",
                                "intensity_scale": "unchanged upstream scale"},
                )
                print(f"  过滤后峰表: {filtered_csv}")
                print(f"  移除 {aligned_removed}/{len(ft)} 个冗余特征 → 保留 {len(ft_filtered)} 个")
        else:
            print(f"  ⚠️ 未找到 {xcms_ft}，跳过对齐级过滤")

    # 摘要
    t_elapsed = time.time() - t_start
    total_features = sum(s["total_features"] for s in sample_stats.values())
    total_redundant = sum(s["redundant_features"] for s in sample_stats.values())
    total_pcgroups = sum(s["pcgroups"] for s in sample_stats.values())

    summary_lines = [
        "=" * 60,
        "  CAMERA Redundant Feature Filtering — 统计摘要",
        "=" * 60,
        f"  输入目录: {input_dir}",
        f"  样本数: {n_samples}",
        f"  总特征数: {total_features}",
        f"  假谱图数: {total_pcgroups}",
        f"  冗余特征数: {total_redundant} ({100*total_redundant/max(total_features,1):.1f}%)",
        f"  非冗余特征数: {total_features - total_redundant}",
        f"  对齐级过滤: 移除 {aligned_removed} 个特征",
        f"  电离模式: {polarity}",
        f"  参数: ppm={ppm}, mzabs={mzabs}, perfwhm={perfwhm}, "
        f"cor_eic_th={cor_eic_th}, sigma={sigma}",
        f"  运行时间: {t_elapsed:.1f} 秒",
        "",
    ]
    for sample, stats in sample_stats.items():
        summary_lines.append(
            f"  {sample}: {stats['total_features']}个特征 → "
            f"{stats['pcgroups']}个假谱图, {stats['redundant_features']}个冗余"
        )
    summary_lines.append("=" * 60)

    summary_out = os.path.join(output_dir, "camera_summary.txt")
    with open(summary_out, "w", encoding="utf-8") as f:
        f.write("\n".join(summary_lines))
    for line in summary_lines:
        print(line)

    return total_features, total_redundant


def _camera_load_wide_table(
    input_dir: str, file_pattern: str
) -> Tuple[pd.DataFrame, List[str]]:
    """读取对齐特征表（宽表）；缺失时从逐样本峰表重建。

    Returns
    -------
    Tuple[pd.DataFrame, List[str]]
        (ft_wide, sample_cols)。ft_wide 含 feature_id, mz, rt_med 及各样本强度列。
    """
    ft_path = os.path.join(input_dir, "feature_table.csv")
    if os.path.isfile(ft_path):
        ft = _parse_peak_table_csv(ft_path)
        sample_cols = ft.attrs["sample_columns"]
        if sample_cols:
            return ft.rename(columns={"rt": "rt_med"}), sample_cols

    # 无合并表：从逐样本峰表重建宽表
    peak_tables = _load_peak_tables_from_dir(input_dir, file_pattern)
    if not peak_tables:
        raise RuntimeError(f"[CAMERA/R] 输入目录无可用峰表: {input_dir}")
    sample_names = list(peak_tables.keys())
    fids: List[str] = []
    mz_of: Dict[str, float] = {}
    rt_of: Dict[str, float] = {}
    for _sn, _df in peak_tables.items():
        for _fid, _m, _r in zip(_df["feature_id"].astype(str), _df["mz"], _df["rt"]):
            _key = str(_fid)
            if _key in mz_of and (
                not np.isclose(mz_of[_key], float(_m), rtol=0, atol=1e-8)
                or not np.isclose(rt_of[_key], float(_r), rtol=0, atol=1e-8)
            ):
                raise ValueError("逐样本峰表的 feature_id 不能证明跨样本对应关系；请先执行特征对齐")
            if _key not in mz_of:
                mz_of[_key] = float(_m)
                rt_of[_key] = float(_r)
                fids.append(_key)
    rows = {}
    for _sn in sample_names:
        _sub = peak_tables[_sn]
        _map = dict(zip(_sub["feature_id"].astype(str),
                        pd.to_numeric(_sub["intensity"], errors="coerce").fillna(0.0)))
        rows[_sn] = [float(_map.get(f, 0.0)) for f in fids]
    ft = pd.DataFrame({"feature_id": fids, "mz": [mz_of[f] for f in fids],
                       "rt_med": [rt_of[f] for f in fids], **rows})
    return ft, sample_names


def _camera_r_script(
    sigma: float,
    perfwhm: float,
    maxcharge: int,
    maxiso: int,
    cor_eic_th: float,
    polarity: str,
) -> str:
    """生成 CAMERA annotate 流程 R 脚本（仿 src/tools/XCMS.py 的 f-string 风格）。

    脚本读三份 CSV（长表峰表/组表/样本表）构造 synthetic xcmsSet（参照
    step3_probe_camera_xcmsset.R 探针），跑官方 annotate 流程并 write.csv 产出
    getPeaklist 完整表。样本数 ≤ 3 时跳过 groupCorr 分支（实测 calcCaS=TRUE
    要求 >3 个样本，见 T0.3 探针与 T1.4 冒烟测试）。
    """
    return f'''{_r_libpaths_prefix()}
suppressMessages(library(xcms))
suppressMessages(library(CAMERA))

args <- commandArgs(trailingOnly = TRUE)
peak_csv <- args[1]
group_csv <- args[2]
sample_csv <- args[3]
out_csv <- args[4]
ppm <- as.numeric(args[5])
mzabs <- as.numeric(args[6])

peaktab <- read.csv(peak_csv, stringsAsFactors = FALSE, check.names = FALSE)
grp <- read.csv(group_csv, stringsAsFactors = FALSE, check.names = FALSE)
sams <- read.csv(sample_csv, stringsAsFactors = FALSE, check.names = FALSE)
peaktab$feature_id <- as.character(peaktab$feature_id)
grp$feature_id <- as.character(grp$feature_id)

nsamp <- nrow(sams)

# ---- synthetic xcmsSet ----
sample_idx <- as.numeric(factor(peaktab$sample, levels = sams$sample))
into <- as.numeric(peaktab$into)
mz <- as.numeric(peaktab$mz)
rt <- as.numeric(peaktab$rt)
mz_tol <- pmax(mz * ppm * 1e-6, mzabs)
peaks_mat <- cbind(
    mz = mz,
    mzmin = mz - mz_tol,
    mzmax = mz + mz_tol,
    rt = rt,
    rtmin = rt - 15,
    rtmax = rt + 15,
    into = into,
    intb = into,
    maxo = into,
    sample = sample_idx
)

grp_mat <- as.matrix(grp[, c("mzmed", "mzmin", "mzmax", "rtmed", "rtmin", "rtmax", "npeaks")])
storage.mode(grp_mat) <- "double"

peaktab$peak_row <- seq_len(nrow(peaktab))
gidx <- split(peaktab$peak_row, peaktab$feature_id)
gidx <- gidx[grp$feature_id]

xs <- new("xcmsSet")
xs@peaks <- peaks_mat
xs@groups <- grp_mat
xs@groupidx <- gidx
xs@phenoData <- data.frame(class = sams$class, row.names = sams$sample, stringsAsFactors = FALSE)
xs@filepaths <- sams$sample
xs@rt <- replicate(nsamp, numeric(0), simplify = FALSE)
xs@filled <- numeric(0)

# ---- annotate flow ----
an <- xsAnnotate(xs, sample = NA)
an <- groupFWHM(an, sigma = {sigma!r}, perfwhm = {perfwhm!r})
an <- findIsotopes(an, maxcharge = {maxcharge!r}, maxiso = {maxiso!r}, ppm = ppm, mzabs = mzabs)
if (nsamp > 3) {{
    an <- groupCorr(an, cor_eic_th = {cor_eic_th!r}, calcCiS = FALSE, calcCaS = TRUE, calcIso = FALSE)
}}
an <- findAdducts(an, ppm = ppm, mzabs = mzabs, polarity = {polarity!r})
pl <- getPeaklist(an)
write.csv(pl, out_csv, row.names = FALSE)
cat(sprintf("peaklist %d x %d -> %s\\n", nrow(pl), ncol(pl), out_csv))
'''


def _camera_nearest_feature(
    mz: Optional[float],
    rt: Optional[float],
    ft_mz: List[float],
    ft_rt: List[float],
    fid_list: list,
    ppm: float,
):
    """(mz, rt) 联合容差最近匹配 feature_id；无匹配返回 None。"""
    if mz is None or rt is None:
        return None
    best_idx, best_dist = None, None
    for j, (m_ref, r_ref) in enumerate(zip(ft_mz, ft_rt)):
        if m_ref is None or r_ref is None:
            continue
        tol = max(ppm * m_ref / 1e6 * 2, 1e-4)
        if abs(mz - m_ref) <= tol and abs(rt - r_ref) <= 5.0:
            dist = abs(mz - m_ref) / max(m_ref, 1e-9) + abs(rt - r_ref) * 1e-5
            if best_dist is None or dist < best_dist:
                best_dist = dist
                best_idx = j
    return fid_list[best_idx] if best_idx is not None else None


def _camera_r_impl(
    input_dir: str,
    output_dir: str,
    file_pattern: str = "*.csv",
    polarity: str = "positive",
    ppm: float = 10.0,
    mzabs: float = 0.01,
    perfwhm: float = 0.6,
    cor_eic_th: float = 0.75,
    sigma: float = 6.0,
    maxcharge: int = 3,
    maxiso: int = 4,
    max_peaks_per_pcgroup: int = 50,
    filter_by_ips: bool = True,
):
    """
    CAMERA R 适配器（engine="r"）。

    生成仿 src/tools/XCMS.py 的 R 脚本：读三份 CSV（长表峰表/组表/样本表）构造
    synthetic xcmsSet，跑官方 annotate 流程（xsAnnotate → groupFWHM →
    findIsotopes → groupCorr → findAdducts → getPeaklist），write.csv 产出
    _camera_raw.csv，经 _run_rscript 执行后解析回 Python，再与 Python 回退共用
    _camera_build_outputs 生成契约输出。

    注意:
    - raw_dir（真实 mzML 目录）在调度器处透传但不用于本实现：synthetic xcmsSet
      纯 CSV 构造，不需要原始文件。
    - 样本数 < 2 时 R 路径不可用（实测单样本 getPeaklist 样本列错乱为
      into/intb/maxo/sample），直接降级 Python 回退实现；样本数 2-3 时 R 脚本
      跳过 groupCorr 分支（实测 calcCaS=TRUE 要求 >3 个样本）。
    - filter_by_ips 控制是否将源内产物 (ips=True) 标为冗余；
      同位素质量过滤由 CAMERA 内部 findIsotopes 处理。
    - max_peaks_per_pcgroup 为 Python 回退的假谱图拆分参数，R 版由 CAMERA 原生
      groupFWHM/groupCorr 处理，不参与 R 脚本。
    """
    print(f"\n[CAMERA/R] 开始冗余特征过滤与注释（R 引擎）...")
    print(f"  输入目录: {input_dir}")
    print(f"  电离模式: {polarity}")
    print(f"  参数: ppm={ppm}, mzabs={mzabs}, perfwhm={perfwhm}, "
          f"cor_eic_th={cor_eic_th}, sigma={sigma}")

    t_start = time.time()

    if not os.path.isdir(input_dir):
        raise FileNotFoundError(f"输入目录不存在: {input_dir}")
    os.makedirs(output_dir, exist_ok=True)

    adduct_rules = _PRIMARY_ADDUCTS_POS if polarity == "positive" else _PRIMARY_ADDUCTS_NEG

    # ---- 1. 读取/重建对齐特征表（宽表）----
    ft, sample_cols = _camera_load_wide_table(input_dir, file_pattern)
    if not sample_cols:
        raise RuntimeError(f"[CAMERA/R] 特征表未识别到样本强度列: {ft.columns.tolist()}")
    nsamp = len(sample_cols)
    print(f"  特征数: {len(ft)}, 样本数: {nsamp}")
    if nsamp < 2:
        # 实测单样本时 CAMERA getPeaklist 的样本列错乱为 into/intb/maxo/sample，
        # R 路径无法产出干净契约输出 → 降级 Python 回退实现（契约一致）。
        print(f"  ℹ️ 样本数 < 2，R 路径不可用，降级 Python 回退实现")
        return _camera_python_impl(
            input_dir=input_dir,
            output_dir=output_dir,
            file_pattern=file_pattern,
            polarity=polarity,
            ppm=ppm,
            mzabs=mzabs,
            perfwhm=perfwhm,
            cor_eic_th=cor_eic_th,
            sigma=sigma,
            maxcharge=maxcharge,
            maxiso=maxiso,
            max_peaks_per_pcgroup=max_peaks_per_pcgroup,
            filter_by_ips=filter_by_ips,
        )

    # ---- 2. 准备 synthetic xcmsSet 输入 CSV（对照 step3_probe_camera_prep.py）----
    peak_rows = []
    grp_rows = []
    for _, row in ft.iterrows():
        fid = row["feature_id"]
        m = float(row["mz"])
        rt = float(row["rt_med"])
        npeaks = 0
        for sc in sample_cols:
            v = row[sc]
            if pd.isna(v):
                into = 0.0
            else:
                into = float(v)
                npeaks += 1
            peak_rows.append((fid, sc, m, rt, into))
        mz_tol = max(mzabs, ppm * m / 1e6)
        grp_rows.append((fid, m, m - mz_tol, m + mz_tol,
                         rt, rt - 15, rt + 15, max(npeaks, 1)))
    peak_df = pd.DataFrame(peak_rows, columns=["feature_id", "sample", "mz", "rt", "into"])
    grp_df = pd.DataFrame(grp_rows, columns=["feature_id", "mzmed", "mzmin", "mzmax",
                                             "rtmed", "rtmin", "rtmax", "npeaks"])
    sam_df = pd.DataFrame({
        "sample": sample_cols,
        "class": [s.rsplit("-", 1)[0] if "-" in str(s) else str(s) for s in sample_cols],
    })

    # ---- 3. 生成并执行 R 脚本 ----
    raw_csv = os.path.join(output_dir, "_camera_raw.csv")
    tmpdir = tempfile.mkdtemp(prefix="camera_r_input_")
    try:
        peak_csv = os.path.join(tmpdir, "camera_peaktable.csv")
        grp_csv = os.path.join(tmpdir, "camera_groups.csv")
        sam_csv = os.path.join(tmpdir, "camera_samples.csv")
        peak_df.to_csv(peak_csv, index=False)
        grp_df.to_csv(grp_csv, index=False)
        sam_df.to_csv(sam_csv, index=False)

        r_script = _camera_r_script(
            sigma=sigma, perfwhm=perfwhm, maxcharge=maxcharge, maxiso=maxiso,
            cor_eic_th=cor_eic_th, polarity=polarity,
        )
        _run_rscript(r_script, peak_csv, grp_csv, sam_csv, raw_csv, str(ppm), str(mzabs))
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)

    if not os.path.isfile(raw_csv):
        raise RuntimeError(f"[CAMERA/R] R 脚本未产出 {raw_csv}")

    # ---- 4. 解析 getPeaklist，回写为契约列 ----
    raw = pd.read_csv(raw_csv)
    _BASE_COLS = {"mz", "mzmin", "mzmax", "rt", "rtmin", "rtmax", "npeaks",
                  "isotopes", "adduct", "pcgroup"}
    r_sample_cols = [c for c in raw.columns if c not in _BASE_COLS]
    if len(r_sample_cols) != nsamp:
        print(f"  ⚠️ R peaklist 样本列数与输入不一致 "
              f"({len(r_sample_cols)} vs {nsamp})，按 R 输出样本列继续")

    n_row = len(raw)
    raw_mz = pd.to_numeric(raw["mz"], errors="coerce").tolist()
    raw_rt = pd.to_numeric(raw["rt"], errors="coerce").tolist()

    # 按行序对应回 feature_id（synthetic xcmsSet 的 group 顺序即 ft 顺序），
    # 并校验 m/z 与 rt 在容差内；不通过的行退回 (mz, rt) 联合最近匹配。
    fid_list = ft["feature_id"].tolist()
    ft_mz = pd.to_numeric(ft["mz"], errors="coerce").tolist()
    ft_rt = pd.to_numeric(ft["rt_med"], errors="coerce").tolist()

    feature_ids = []
    for i in range(n_row):
        m, r = raw_mz[i], raw_rt[i]
        fid = None
        if i < len(fid_list):
            m_ref, r_ref = ft_mz[i], ft_rt[i]
            if (m is not None and r is not None and m_ref is not None
                    and r_ref is not None
                    and abs(m - m_ref) <= max(ppm * m_ref / 1e6 * 2, 1e-4)
                    and abs(r - r_ref) <= 1.0):
                fid = fid_list[i]
        if fid is None:
            fid = _camera_nearest_feature(m, r, ft_mz, ft_rt, fid_list, ppm)
        feature_ids.append(fid if fid is not None else f"UNMAPPED_{i}")

    # ---- 注解列（特征级，各样本一致）----
    if "pcgroup" in raw.columns:
        pcgroup = raw["pcgroup"].fillna(-1).astype(int).tolist()
        raw_pg = raw["pcgroup"]
        sizes = raw_pg.map(raw_pg.value_counts())
        pcgroup_size = sizes.fillna(0).astype(int).tolist()
    else:
        pcgroup = [-1] * n_row
        pcgroup_size = [1] * n_row

    isotope_labels = []
    isotope_groups = []
    if "isotopes" in raw.columns:
        _iso_vals = raw["isotopes"].astype(str)
    else:
        _iso_vals = pd.Series([""] * n_row)
    for v in _iso_vals:
        v = str(v).strip()
        mch = re.match(r"^\[(\d+)\](.*)$", v)
        if mch:
            isotope_groups.append(int(mch.group(1)))
            isotope_labels.append(mch.group(2))  # 剥掉 [n] 前缀，如 "[M+1]+"
        elif v and v.lower() != "nan":
            isotope_groups.append(-1)
            isotope_labels.append(v)
        else:
            isotope_groups.append(-1)
            isotope_labels.append("")

    adduct_labels = []
    neutral_masses = []
    is_ips_list = []
    if "adduct" in raw.columns:
        _add_vals = raw["adduct"].astype(str)
    else:
        _add_vals = pd.Series([""] * n_row)
    for v in _add_vals:
        v = str(v).strip()
        pairs = re.findall(r"(\[[^\]]+\]\d*[+-]?)\s+(\d+(?:\.\d+)?)", v)
        if not pairs:
            adduct_labels.append("")
            neutral_masses.append(np.nan)
            is_ips_list.append(False)
            continue
        # 优先准分子离子（quasi=True），其次 oidscore 最高的加合物
        def _adduct_key(p):
            _rule = adduct_rules.get(p[0], {})
            return (1 if _rule.get("quasi", False) else 0, _rule.get("oidscore", 0.0))
        best_label, best_mass = max(pairs, key=_adduct_key)
        adduct_labels.append(best_label)
        neutral_masses.append(round(float(best_mass), 4))
        _rule = adduct_rules.get(best_label)
        if _rule is None:
            # 未知规则没有足够信息判断为源内产物，保守地只保留注释、不删除。
            is_ips_list.append(False)
        else:
            is_ips_list.append(bool(_rule.get("ips", False)))

    # is_redundant: 同位素（非 [M]+）+ 可选的源内产物。
    is_redundant_list = []
    for i in range(n_row):
        if isotope_labels[i] and "[M]+" not in isotope_labels[i]:
            is_redundant_list.append(True)
        elif filter_by_ips and is_ips_list[i]:
            is_redundant_list.append(True)
        else:
            is_redundant_list.append(False)

    # ---- 5. 构造逐样本注释帧 + 样本统计 ----
    n_pcgroups = len(set(p for p in pcgroup if p != -1))
    n_isotopes = sum(1 for l in isotope_labels if l)
    n_adducts = sum(1 for l in adduct_labels if l)
    n_redundant = sum(1 for x in is_redundant_list if x)
    annotated_frames = []
    sample_stats = {}
    for sc in r_sample_cols:
        frame_data = {
            "sample": [sc] * n_row,
            "feature_id": feature_ids,
            "mz": raw_mz,
            "rt": raw_rt,
            "intensity": pd.to_numeric(raw[sc], errors="coerce").fillna(0.0),
            "pcgroup": pcgroup,
            "pcgroup_size": pcgroup_size,
            "isotopes": isotope_labels,
            "isotope_group": isotope_groups,
            "adduct": adduct_labels,
            "neutral_mass": neutral_masses,
            "is_ips": is_ips_list,
            "is_redundant": is_redundant_list,
            "neutral_loss": [""] * n_row,
        }
        for col in ("mzmin", "mzmax", "rtmin", "rtmax", "npeaks"):
            if col in raw.columns:
                frame_data[col] = pd.to_numeric(raw[col], errors="coerce")
        frame = pd.DataFrame(frame_data)
        annotated_frames.append(frame)
        sample_stats[sc] = {
            "total_features": n_row,
            "pcgroups": n_pcgroups,
            "singleton_features": sum(1 for p in pcgroup if p == -1),
            "isotope_annotated": n_isotopes,
            "adduct_annotated": n_adducts,
            "neutral_losses": 0,
            "redundant_features": n_redundant,
            "non_redundant_features": n_row - n_redundant,
        }

    # ---- 6. 契约输出（与 Python 回退共用）----
    total_features, total_redundant = _camera_build_outputs(
        output_dir=output_dir,
        input_dir=input_dir,
        annotated_frames=annotated_frames,
        sample_stats=sample_stats,
        n_samples=nsamp,
        polarity=polarity,
        ppm=ppm,
        mzabs=mzabs,
        perfwhm=perfwhm,
        cor_eic_th=cor_eic_th,
        sigma=sigma,
        t_start=t_start,
    )

    print(f"\n✅ [CAMERA/R] 冗余特征过滤完成!")

    if total_redundant == 0 and total_features > 0:
        print(f"\n💡 提示: 未检测到冗余特征。建议:")
        print(f"    - 放宽 perfwhm (当前 {perfwhm}) → 尝试 0.8-1.0")
        print(f"    - 增大 mzabs (当前 {mzabs}) → 尝试 0.015-0.02")
        print(f"    - 检查加合物规则表是否适合当前电离模式")


def _camera_python_impl(
    input_dir: str,
    output_dir: str,
    file_pattern: str = "*.csv",
    polarity: str = "positive",
    ppm: float = 10.0,
    mzabs: float = 0.01,
    perfwhm: float = 0.6,
    cor_eic_th: float = 0.75,
    sigma: float = 6.0,
    maxcharge: int = 3,
    maxiso: int = 4,
    max_peaks_per_pcgroup: int = 50,
    filter_by_ips: bool = True,
):
    """
    Python 回退实现（R 包不可用时使用）。

    基于 CAMERA 算法对 LC-MS 峰表进行冗余特征识别与注释。

    CAMERA 的核心功能:
    1. 假谱图分组 — 基于 RT 窗口将共流出的峰归入同一假谱图
    2. 同位素注释 — 识别 ¹³C, ³⁴S 等同位素峰
    3. 跨样本峰强度相关代理 — 无原始色谱数据时辅助验证假谱图内峰
    4. 加合物注释 — 基于规则表识别加合物和源内碎片
    5. 中性丢失筛选 — 检测假谱图内的中性丢失
    6. 冗余标记 — 标记需要在下游分析中合并的特征

    算法流程:
    1. 加载峰表 → 按 m/z 排序
    2. 假谱图分组 (groupFWHM) — 使用 FWHM 模型计算 RT 窗口，
       将落在同一窗口内的峰归入同一假谱图
    3. 同位素注释 (findIsotopes) — 在每个假谱图内搜索同位素模式
    4. 加合物注释 (findAdducts) — 基于规则表匹配加合物
    5. 中性丢失筛选 (findNeutralLoss) — 检测已知中性丢失
    6. 输出带注释的峰表和冗余特征报告

    特点:
    - 无需 R 的 CAMERA 近似回退实现
    - 支持正/负离子模式
    - 支持自定义加合物规则表
    - 标记冗余特征 (ips=True 的源内产物) 以便下游过滤
    - 输出的 pcgroup 列可直接用于特征合并

    参考:
        Kuhl et al. "CAMERA: an integrated strategy for compound spectra
        extraction and annotation of LC-MS data sets."
        Analytical Chemistry, 2012, 84(1), 283–289.

    Parameters
    ----------
    input_dir : str
        输入目录，包含峰表 CSV 文件。
    output_dir : str
        输出目录。
    file_pattern : str, default="*.csv"
        峰表 CSV 文件匹配模式。
    polarity : str, default="positive"
        电离模式: "positive" 或 "negative"。
    ppm : float, default=10.0
        质量精度 (ppm)，用于 m/z 匹配容差。
    mzabs : float, default=0.01
        绝对 m/z 容差 (Da)，用于同位素匹配。
    perfwhm : float, default=0.6
        FWHM 模型的峰宽系数。值越大，假谱图的 RT 窗口越宽。
        CAMERA 默认 0.6，对应典型 UHPLC 条件。
    cor_eic_th : float, default=0.75
        跨样本峰强度相关代理的最小 Pearson 相关系数阈值。
        该代理不是真实 EIC；少于 3 个样本时不参与冗余判定。
    sigma : float, default=6.0
        假谱图 RT 窗口的标准差乘数。值越大，包含的峰越多。
    maxcharge : int, default=3
        最大电荷状态。同位素搜索的电荷上限：
        质量差 = 中性同位素差 / z（z=1..maxcharge）。
        maxcharge=1 时退化为仅考虑中性质荷（对应旧行为）。
    maxiso : int, default=4
        最大同位素数量。识别 [M] 到 [M+maxiso-1] 的同位素。
    max_peaks_per_pcgroup : int, default=50
        每个假谱图的最大峰数。超过此值将尝试拆分为小假谱图。
    filter_by_ips : bool, default=True
        是否在输出中标记源内产物 (ips=True) 为冗余特征。

    Outputs
    -------
    {output_dir}/
    ├── {sample}_camera_annotated.csv     — 带 CAMERA 注释的峰表
    ├── {sample}_camera_pcgroups.csv      — 假谱图汇总
    ├── {sample}_camera_redundant.csv     — 冗余特征列表 (ips + 同位素)
    ├── all_camera_annotated.csv          — 合并注释峰表
    └── camera_summary.txt                — 统计摘要
    """
    print(f"\n[CAMERA] 开始冗余特征过滤与注释...")
    print(f"  输入目录: {input_dir}")
    print(f"  电离模式: {polarity}")
    print(f"  参数: ppm={ppm}, mzabs={mzabs}, perfwhm={perfwhm}, "
          f"cor_eic_th={cor_eic_th}, sigma={sigma}")

    t_start = time.time()

    if not os.path.isdir(input_dir):
        raise FileNotFoundError(f"输入目录不存在: {input_dir}")

    os.makedirs(output_dir, exist_ok=True)

    # 选择加合物规则表
    adduct_rules = _PRIMARY_ADDUCTS_POS if polarity == "positive" else _PRIMARY_ADDUCTS_NEG

    # 加载峰表
    peak_tables = _load_peak_tables_from_dir(input_dir, file_pattern)
    print(f"  加载 {len(peak_tables)} 个峰表")

    # 构建跨样本强度序列（供 cor_eic_th 相关性代理用）。
    # feature_id -> 跨样本强度向量（按固定样本顺序，缺失样本记 0）。
    # 这不是从原始色谱提取的 EIC，不能等同于 CAMERA groupCorr 的 EIC 证据。
    _sample_order = list(peak_tables.keys())
    feature_intensity: Dict[str, np.ndarray] = {}
    for _sn, _df in peak_tables.items():
        for _fid, _int in zip(
            _df["feature_id"].astype(str),
            pd.to_numeric(_df["intensity"], errors="coerce").fillna(0.0),
        ):
            _vec = feature_intensity.setdefault(_fid, np.zeros(len(_sample_order)))
            _vec[_sample_order.index(_sn)] = float(_int)

    all_annotated = []
    sample_stats = {}

    for sample_name, df in peak_tables.items():
        print(f"\n  --- 处理样本: {sample_name} ({len(df)} 个特征) ---")

        # ============================================
        # Step 1: 假谱图分组 (groupFWHM)
        # ============================================
        # 参照 CAMERA::groupFWHM: 使用基于 FWHM 的 RT 窗口
        # perfwhm 参数控制窗口宽度: window = perfwhm * (rt - rt_min) + min_width
        print(f"    [1/6] 假谱图分组 (groupFWHM)...")

        df_sorted = df.sort_values("rt").reset_index(drop=True)

        # 估计峰宽 (FWHM): 使用 CAMERA 的 FWHM 估计方法
        # FWHM ≈ perfwhm * baseline_peak_width，其中 baseline_peak_width 为典型峰宽
        # 简化: 估计的 FWHM 约为中位 RT 范围 / N_peaks * perfwhm * 10
        rt_values = df_sorted["rt"].values
        if len(rt_values) > 1:
            estimated_peak_width = np.median(np.diff(np.sort(rt_values)[:min(100, len(rt_values))]))
            if estimated_peak_width <= 0:
                estimated_peak_width = (rt_values[-1] - rt_values[0]) / len(rt_values) * 5
        else:
            estimated_peak_width = 5.0

        # FWHM 模型的 RT 窗口: window = sigma * perfwhm * estimated_peak_width / 2.355
        # (2.355 是 FWHM 与 sigma 的转换因子)
        rt_window = sigma * perfwhm * estimated_peak_width / 2.355
        rt_window = max(rt_window, 2.0)  # 最小 2 秒
        rt_window = min(rt_window, 120.0)  # 最大 120 秒
        print(f"      估计峰宽: {estimated_peak_width:.1f}s, RT 窗口: {rt_window:.1f}s")

        # 按 RT 分组
        pcgroups = []  # list of list of indices
        current_group = [0]
        current_max_rt = rt_values[0]

        for i in range(1, len(df_sorted)):
            if rt_values[i] - current_max_rt <= rt_window and len(current_group) < max_peaks_per_pcgroup:
                current_group.append(i)
                current_max_rt = max(current_max_rt, rt_values[i])
            else:
                if len(current_group) >= 2:
                    pcgroups.append(current_group)
                current_group = [i]
                current_max_rt = rt_values[i]

        if len(current_group) >= 2:
            pcgroups.append(current_group)

        print(f"      创建 {len(pcgroups)} 个假谱图 (平均 {sum(len(g) for g in pcgroups)/max(len(pcgroups), 1):.1f} 个峰/组)")

        # ============================================
        # Step 2: 假谱图内峰验证
        # ============================================
        # 注: 完整 EIC 相关性验证需要原始谱图数据来构建 EIC。
        # 这里基于峰的 RT 和 m/z 接近程度进行代理验证。
        # 当有原始数据时，应替换为实际的 EIC 提取和相关性计算。
        print(f"    [2/6] 假谱图内峰验证...")

        validated_groups = []
        for group_indices in pcgroups:
            group_df = df_sorted.iloc[group_indices]
            # 基于 m/z 分布检查: 如果组内 m/z 方差过大，可能混合了不同化合物
            mz_range = group_df["mz"].max() - group_df["mz"].min()
            median_mz = group_df["mz"].median()

            # m/z 范围合理性检查: 10 ppm 内不应超过 1000 Da 的范围
            expected_mz_range = ppm * median_mz / 1e6 * len(group_df)
            if mz_range <= max(expected_mz_range * 3, 5.0):
                validated_groups.append(group_indices)
            else:
                # 拆分为子组（按 m/z 聚类）
                mz_values = group_df["mz"].values
                split_points = []
                for j in range(1, len(mz_values)):
                    if (mz_values[j] - mz_values[j - 1]) > ppm * mz_values[j - 1] / 1e6 * 3:
                        split_points.append(j)
                if split_points:
                    start = 0
                    for sp in split_points + [len(mz_values)]:
                        sub_indices = [group_indices[j] for j in range(start, sp)]
                        if len(sub_indices) >= 2:
                            validated_groups.append(sub_indices)
                        start = sp
                else:
                    validated_groups.append(group_indices)

        print(f"      验证后保留 {len(validated_groups)} 个假谱图")

        # ============================================
        # Step 2b: 跨样本峰强度相关性代理 — 激活 cor_eic_th
        # ============================================
        # 伪谱内特征两两计算跨样本峰强度序列的 Pearson 相关。
        # cor > cor_eic_th 且 m/z 差在容差内 → 判为相关冗余对，
        # 标记其中 m/z 较高者为冗余（与同位素/加合物"高 m/z 卫星"惯例一致）。
        # 两样本 Pearson 必为 +/-1，不能作为删峰证据；少于 3 个样本时跳过。
        # 相关未定义（序列缺失/全 0/方差为 0）时按"不相关"处理。
        print(f"    [2b/6] 跨样本峰强度相关性代理 (cor_eic_th={cor_eic_th})...")

        correlated_redundant = set()  # 组内被相关性判为冗余的 df_sorted 索引
        for _g_indices in validated_groups if len(_sample_order) >= 3 else []:
            _g_df = df_sorted.iloc[_g_indices]
            _mz_arr = _g_df["mz"].values
            _fid_arr = _g_df["feature_id"].astype(str).values
            for _i in range(len(_g_df)):
                for _j in range(_i + 1, len(_g_df)):
                    _mz_tol = max(mzabs, ppm * max(_mz_arr[_i], _mz_arr[_j]) / 1e6)
                    if abs(_mz_arr[_i] - _mz_arr[_j]) > _mz_tol:
                        continue
                    _corr = _pearson_corr(
                        feature_intensity.get(_fid_arr[_i]),
                        feature_intensity.get(_fid_arr[_j]),
                    )
                    if _corr is None or not (_corr > cor_eic_th):
                        continue
                    _hi = _i if _mz_arr[_i] > _mz_arr[_j] else _j
                    correlated_redundant.add(_g_indices[_hi])
        if correlated_redundant:
            print(f"      相关性判定 {len(correlated_redundant)} 个冗余特征")

        # ============================================
        # Step 3: 同位素注释 (findIsotopes)
        # ============================================
        print(f"    [3/6] 同位素注释 (findIsotopes)...")

        isotope_annotations = {}  # feature_idx -> {isotope_group, isotope_label}

        for group_indices in validated_groups:
            group_df = df_sorted.iloc[group_indices]
            mz_arr = group_df["mz"].values
            int_arr = group_df["intensity"].values
            indices_arr = np.array(group_indices)

            # 按 m/z 排序
            sort_idx = np.argsort(mz_arr)
            mz_sorted = mz_arr[sort_idx]
            int_sorted = int_arr[sort_idx]
            idx_sorted = indices_arr[sort_idx]

            iso_group_id = 0
            assigned = set()

            for i in range(len(mz_sorted)):
                if i in assigned:
                    continue

                # 尝试匹配同位素模式
                iso_chain = [i]           # 链中每个元素在 mz_sorted 中的位置
                chain_errors = [0.0]      # 与 iso_chain 对齐: 各级匹配的 ppm 误差（基峰为 0）
                current_mz = mz_sorted[i]
                current_int = int_sorted[i]

                for iso_level in range(1, maxiso):
                    # 电荷感知质量差: 中性同位素差 / z (z=1..maxcharge)
                    # maxcharge=1 时退化为旧行为（仅中性质荷）。
                    best_match = None
                    best_diff = float("inf")
                    best_error = None
                    for z in range(1, maxcharge + 1):
                        target_mass_diff = (
                            _ISOTOPE_MASS_DIFFS.get(f"[M+{iso_level}]", iso_level * 1.003355)
                        ) / z
                        target_mz = current_mz + target_mass_diff

                        # 在容差范围内找匹配
                        for j in range(len(mz_sorted)):
                            if j in assigned or j in iso_chain:
                                continue
                            diff = abs(mz_sorted[j] - target_mz)
                            mz_tol = max(mzabs, ppm * target_mz / 1e6)
                            if diff < mz_tol:
                                # 强度检查: 同位素峰强度应显著低于单同位素峰
                                if int_sorted[j] < current_int * 2:  # 防止异常高
                                    if diff < best_diff:
                                        best_diff = diff
                                        best_match = j
                                        best_error = diff / target_mz * 1e6

                    if best_match is not None:
                        iso_chain.append(best_match)
                        chain_errors.append(best_error)

                # 如果找到至少一个同位素，则标注整个链
                if len(iso_chain) > 1:
                    iso_group_id += 1
                    for level, pos in enumerate(iso_chain):
                        feat_idx = idx_sorted[pos]
                        if level == 0:
                            label = f"[{iso_group_id}][M]+"
                        else:
                            label = f"[{iso_group_id}][M+{level}]+"
                        isotope_annotations[feat_idx] = {
                            "isotope_group": iso_group_id,
                            "isotope_label": label,
                            "mass_error_ppm": chain_errors[level],
                        }
                        assigned.add(pos)

        n_isotope = len(isotope_annotations)
        print(f"      注释 {n_isotope} 个同位素特征 (共 {len(set(a['isotope_group'] for a in isotope_annotations.values()))} 个同位素簇)")

        # ============================================
        # Step 4: 加合物注释 (findAdducts)
        # ============================================
        print(f"    [4/6] 加合物注释 (findAdducts)...")

        adduct_annotations = {}  # feature_idx -> list of possible adducts

        for group_indices in validated_groups:
            group_df = df_sorted.iloc[group_indices]
            mz_arr = group_df["mz"].values
            indices_arr = np.array(group_indices)

            # 取强度最高的几个峰作为可能的单同位素峰
            top_indices = np.argsort(group_df["intensity"].values)[::-1][:min(5, len(group_df))]

            for base_pos in top_indices:
                base_mz = mz_arr[base_pos]
                base_idx = indices_arr[base_pos]

                # 假设 base_mz 是加合物 m/z，反推中性质量
                for adduct_name, rule in adduct_rules.items():
                    if rule["charge"] == 0:
                        continue

                    # m/z = (nmol * M + massdiff) / |charge|
                    # 所以: M = (m/z * |charge| - massdiff) / nmol
                    neutral_mass = (base_mz * abs(rule["charge"]) - rule["massdiff"]) / rule["nmol"]

                    if neutral_mass <= 0:
                        continue

                    # 搜索假谱图内其他峰是否为其他加合物形式
                    for j in range(len(mz_arr)):
                        if j == base_pos:
                            continue
                        other_mz = mz_arr[j]
                        other_idx = indices_arr[j]

                        for other_name, other_rule in adduct_rules.items():
                            if other_rule["charge"] == 0:
                                continue
                            if other_name == adduct_name:
                                continue

                            predicted_mz = (other_rule["nmol"] * neutral_mass + other_rule["massdiff"]) / abs(other_rule["charge"])
                            mz_tol = max(mzabs, ppm * predicted_mz / 1e6)

                            if abs(other_mz - predicted_mz) < mz_tol:
                                # 找到匹配的加合物对
                                if base_idx not in adduct_annotations:
                                    adduct_annotations[base_idx] = []
                                if other_idx not in adduct_annotations:
                                    adduct_annotations[other_idx] = []

                                base_annotation = {
                                    "adduct": adduct_name,
                                    "neutral_mass": round(neutral_mass, 4),
                                    "paired_with": other_idx,
                                    "paired_adduct": other_name,
                                    "is_ips": rule.get("ips", False),
                                }
                                other_annotation = {
                                    "adduct": other_name,
                                    "neutral_mass": round(neutral_mass, 4),
                                    "paired_with": base_idx,
                                    "paired_adduct": adduct_name,
                                    "is_ips": other_rule.get("ips", False),
                                }

                                # 去重
                                if not any(a["adduct"] == base_annotation["adduct"] and
                                          a["paired_adduct"] == base_annotation["paired_adduct"]
                                          for a in adduct_annotations[base_idx]):
                                    adduct_annotations[base_idx].append(base_annotation)
                                if not any(a["adduct"] == other_annotation["adduct"] and
                                          a["paired_adduct"] == other_annotation["paired_adduct"]
                                          for a in adduct_annotations[other_idx]):
                                    adduct_annotations[other_idx].append(other_annotation)

        n_adduct = len(adduct_annotations)
        n_ips = sum(1 for v in adduct_annotations.values()
                    for a in v if a.get("is_ips", False))
        print(f"      注释 {n_adduct} 个特征含加合物假设 (其中 {n_ips} 个为源内产物)")

        # ============================================
        # Step 5: 中性丢失筛选 (findNeutralLoss)
        # ============================================
        print(f"    [5/6] 中性丢失筛选 (findNeutralLoss)...")

        neutral_loss_annotations = {}  # feature_pair -> neutral_loss_name

        for group_indices in validated_groups:
            group_df = df_sorted.iloc[group_indices]
            mz_arr = group_df["mz"].values
            indices_arr = np.array(group_indices)

            for i in range(len(mz_arr)):
                for j in range(i + 1, len(mz_arr)):
                    mass_diff = abs(mz_arr[i] - mz_arr[j])

                    for loss_name, loss_mass in _NEUTRAL_LOSSES.items():
                        mz_tol = max(mzabs, ppm * max(mz_arr[i], mz_arr[j]) / 1e6)
                        if abs(mass_diff - loss_mass) < mz_tol:
                            # 从高质量到低质量的中性丢失
                            if mz_arr[i] > mz_arr[j]:
                                pair = (indices_arr[i], indices_arr[j])
                            else:
                                pair = (indices_arr[j], indices_arr[i])
                            neutral_loss_annotations[pair] = loss_name

        print(f"      检测到 {len(neutral_loss_annotations)} 个中性丢失")

        # ============================================
        # Step 6: 构建输出
        # ============================================
        print(f"    [6/6] 构建带注释的峰表...")

        # 创建 pcgroup 列
        df_sorted["pcgroup"] = -1
        df_sorted["pcgroup_size"] = 1
        for pg_id, group_indices in enumerate(validated_groups):
            for idx in group_indices:
                df_sorted.loc[idx, "pcgroup"] = pg_id + 1
                df_sorted.loc[idx, "pcgroup_size"] = len(group_indices)

        # 添加同位素注释
        df_sorted["isotopes"] = ""
        df_sorted["isotope_group"] = -1
        for feat_idx, anno in isotope_annotations.items():
            df_sorted.loc[feat_idx, "isotopes"] = anno["isotope_label"]
            df_sorted.loc[feat_idx, "isotope_group"] = anno["isotope_group"]

        # 添加加合物注释
        df_sorted["adduct"] = ""
        df_sorted["neutral_mass"] = np.nan
        df_sorted["is_ips"] = False
        df_sorted["is_redundant"] = False

        for feat_idx, annotations in adduct_annotations.items():
            # 优先选择 quasi=True 的加合物
            best = max(annotations, key=lambda a: (
                1 if adduct_rules.get(a["adduct"], {}).get("quasi", False) else 0,
                adduct_rules.get(a["adduct"], {}).get("oidscore", 0)
            ))
            df_sorted.loc[feat_idx, "adduct"] = best["adduct"]
            df_sorted.loc[feat_idx, "neutral_mass"] = best["neutral_mass"]
            df_sorted.loc[feat_idx, "is_ips"] = best.get("is_ips", False)

        # 标记冗余特征:
        # 1. 同位素峰 ([M+1]+, [M+2]+, ...)
        # 2. 源内产物 (脱水、脱氨等)
        # 3. 多聚体 ([2M+H]+, [2M+Na]+, ...)
        # 4. 跨样本峰强度相关代理判定的冗余对 (cor_eic_th)
        for feat_idx in range(len(df_sorted)):
            # 同位素: 如果不是 [M]+ (即单同位素峰)，则是冗余
            iso_label = df_sorted.loc[feat_idx, "isotopes"]
            if iso_label and "[M]+" not in str(iso_label):
                df_sorted.loc[feat_idx, "is_redundant"] = True

            # 加合物: 如果是 ips (源内产物)，则是冗余
            if filter_by_ips and df_sorted.loc[feat_idx, "is_ips"]:
                df_sorted.loc[feat_idx, "is_redundant"] = True

            # 中性丢失: 如果该特征作为中性丢失对中的低质量端
            # (即它是另一特征脱去某基团后的产物)
            for (high_mz_idx, low_mz_idx), _loss_name in neutral_loss_annotations.items():
                if filter_by_ips and feat_idx == low_mz_idx:
                    df_sorted.loc[feat_idx, "is_redundant"] = True

            # 跨样本峰强度相关代理: 组内强相关 + m/z 在容差内的对
            if feat_idx in correlated_redundant:
                df_sorted.loc[feat_idx, "is_redundant"] = True

        # 添加中性丢失注释
        df_sorted["neutral_loss"] = ""
        for (high_mz_idx, low_mz_idx), loss_name in neutral_loss_annotations.items():
            df_sorted.loc[high_mz_idx, "neutral_loss"] = f"donor_of_{loss_name}"
            df_sorted.loc[low_mz_idx, "neutral_loss"] = f"product_of_{loss_name}"

        # all_camera_annotated.csv 是逐样本长表，必须保留样本身份。
        df_sorted["sample"] = sample_name

        # 保存结果
        # 带注释的完整峰表
        annotated_csv = os.path.join(output_dir, f"{sample_name}_camera_annotated.csv")
        df_sorted.to_csv(annotated_csv, index=False)
        print(f"      ✅ {annotated_csv}")

        # 假谱图汇总
        pcgroup_summary = []
        for pg_id, group_indices in enumerate(validated_groups):
            group_df = df_sorted.iloc[group_indices]
            n_isotope = sum(1 for _, r in group_df.iterrows() if r["isotopes"])
            n_adduct = sum(1 for _, r in group_df.iterrows() if r["adduct"])
            n_redundant = sum(1 for _, r in group_df.iterrows() if r["is_redundant"])
            pcgroup_summary.append({
                "pcgroup": pg_id + 1,
                "n_features": len(group_df),
                "mz_min": round(group_df["mz"].min(), 4),
                "mz_max": round(group_df["mz"].max(), 4),
                "rt_min": round(group_df["rt"].min(), 2),
                "rt_max": round(group_df["rt"].max(), 2),
                "n_isotopes": n_isotope,
                "n_adducts": n_adduct,
                "n_redundant": n_redundant,
                "n_non_redundant": len(group_df) - n_redundant,
            })
        if pcgroup_summary:
            pcgroup_df = pd.DataFrame(pcgroup_summary)
            pcgroup_csv = os.path.join(output_dir, f"{sample_name}_camera_pcgroups.csv")
            pcgroup_df.to_csv(pcgroup_csv, index=False)
            print(f"      ✅ {pcgroup_csv}")

        # 冗余特征列表
        redundant_df = df_sorted[df_sorted["is_redundant"]].copy()
        if len(redundant_df) > 0:
            redundant_csv = os.path.join(output_dir, f"{sample_name}_camera_redundant.csv")
            redundant_df.to_csv(redundant_csv, index=False)
            print(f"      ✅ {redundant_csv} ({len(redundant_df)} 个冗余特征)")

        # 统计
        n_total = len(df_sorted)
        n_redundant = df_sorted["is_redundant"].sum()
        n_pcgroups = len(validated_groups)
        n_singleton = (df_sorted["pcgroup"] == -1).sum()

        sample_stats[sample_name] = {
            "total_features": n_total,
            "pcgroups": n_pcgroups,
            "singleton_features": n_singleton,
            "isotope_annotated": n_isotope,
            "adduct_annotated": n_adduct,
            "neutral_losses": len(neutral_loss_annotations),
            "redundant_features": n_redundant,
            "non_redundant_features": n_total - n_redundant,
        }

        all_annotated.append(df_sorted)

        print(f"      统计: {n_total} 个特征 → {n_pcgroups} 个假谱图, "
              f"{n_redundant} 个冗余特征 ({100*n_redundant/max(n_total, 1):.1f}%)")

    # ============================================
    # 契约输出（合并注释表 + 对齐级过滤 + 摘要；python/r 共用）
    # ============================================
    total_features, total_redundant = _camera_build_outputs(
        output_dir=output_dir,
        input_dir=input_dir,
        annotated_frames=all_annotated,
        sample_stats=sample_stats,
        n_samples=len(peak_tables),
        polarity=polarity,
        ppm=ppm,
        mzabs=mzabs,
        perfwhm=perfwhm,
        cor_eic_th=cor_eic_th,
        sigma=sigma,
        t_start=t_start,
    )

    print(f"\n✅ [CAMERA] 冗余特征过滤完成!")

    if total_redundant == 0 and total_features > 0:
        print(f"\n💡 提示: 未检测到冗余特征。建议:")
        print(f"    - 放宽 perfwhm (当前 {perfwhm}) → 尝试 0.8-1.0")
        print(f"    - 增大 mzabs (当前 {mzabs}) → 尝试 0.015-0.02")
        print(f"    - 检查加合物规则表是否适合当前电离模式")



# ═══════════════════════════════════════════════════════════════════════════════
# RAMClust — 基于分析行为相似性的特征聚类
# ═══════════════════════════════════════════════════════════════════════════════
# 参考: Broeckling, C. D., Afsar, F. A., Neumann, S., Ben-Hur, A., & Prenni, J. E.
#       "RAMClust: A Novel Feature Clustering Method Enables Spectral-Matching-Based
#       Annotation for Metabolomics Data."
#       Analytical Chemistry, 2014, 86(14), 6812–6817.
#       https://doi.org/10.1021/ac501530d
#
#       以及 Broeckling et al. "Enabling Efficient and Confident Annotation of
#       LC-MS Metabolomics Data through MS1 Spectrum and Time Prediction."
#       Analytical Chemistry, 2016, 88(18), 9226–9234.
#       https://doi.org/10.1021/acs.analchem.6b02479
#
# 官方文档: https://cran.r-project.org/web/packages/RAMClustR/
#
# RAMClust 的核心算法:
#   1. 相似性计算 — 对每对特征计算两个维度的相似性:
#      a) 保留时间相似性: S_rt = exp(-((rt_i - rt_j) / st)^2)
#      b) 强度相关性: 跨样本的 Pearson/Spearman 相关系数
#   2. 联合相似性: S_combined = S_rt^sr_weight × cor^cor_weight
#   3. 层次聚类 (HCA) — 将相似性矩阵作为距离度量进行聚类
#   4. 动态树切割 (dynamicTreeCut) — 确定最优聚类数量
#   5. 谱图整合 — 对每个聚类，将成员的丰度矩阵合并为"化合物谱"
#   6. 分子离子推断 (findMain) — 推断每个聚类中最可能是
#      分子离子的特征
#
# 工作流位置:
#   峰检测 → 峰对齐 → 缺失峰填充 → [RAMClust 聚类] → 差异分析 → 鉴定
#
# RAMClust 将冗余特征聚类为"化合物"谱图，使得每个"化合物"
# 只有一个定量值进入下游分析。与 CAMERA 不同，RAMClust 不依赖
# 加合物规则表，而是通过数据驱动的相似性发现冗余模式。

# RAMClust
def redundant_feature_filtering_ramclust_impl(
    input_dir: str,
    output_dir: str,
    file_pattern: str = "*.csv",
    st: float = 5.0,
    sr: float = 0.5,
    maxt: float = 2.0,
    deep_split: int = 2,
    min_module_size: int = 2,
    cor_method: str = "pearson",
    linkage_method: str = "average",
    normalize_method: str = "none",
    qc_tag: Optional[str] = "QC",
    blank_tag: Optional[str] = "Blank",
    cv_threshold: float = 0.3,
    feature_filter_blanks: bool = True,
    feature_filter_cv: bool = True,
    blocksize: int = 2000,
    collapse_method: str = "max",
    max_features: int = 8000,
    engine: str = "auto",
):
    """
    冗余特征过滤 — RAMClust 调度器。

    根据 engine 选择执行引擎:
      - "r"      : 调用 R 版 RAMClustR（_ramclust_r_impl：ms CSV → ramclustR()）
      - "python" : 调用 Python 回退实现
      - "auto"   : 优先 R，R 包不可用时回退 Python

    注: blocksize 在 engine="r" 下透传至 R 的 ramclustR(blocksize=)，控制 R 端
    块状聚类计算的分块大小；st/maxt 与输入 RT 均以秒为单位。Python 回退的
    sr/deep_split 仍是兼容性启发式参数，见 _ramclust_python_impl docstring。

    Parameters
    ----------
    engine : str, default="auto"
        执行引擎: "auto" | "r" | "python"。
    """
    eng = _resolve_engine("RAMClustR", engine)
    _validate_step3_params("RAMClustR", {
        "st": st,
        "sr": sr,
        "maxt": maxt,
        "deep_split": deep_split,
        "min_module_size": min_module_size,
        "blocksize": blocksize,
        "collapse_method": collapse_method,
        "cor_method": cor_method,
        "linkage_method": linkage_method,
        "normalize_method": normalize_method,
    })
    if eng == "r":
        return _ramclust_r_impl(
            input_dir=input_dir,
            output_dir=output_dir,
            file_pattern=file_pattern,
            st=st,
            sr=sr,
            maxt=maxt,
            deep_split=deep_split,
            min_module_size=min_module_size,
            cor_method=cor_method,
            linkage_method=linkage_method,
            normalize_method=normalize_method,
            qc_tag=qc_tag,
            blank_tag=blank_tag,
            cv_threshold=cv_threshold,
            feature_filter_blanks=feature_filter_blanks,
            feature_filter_cv=feature_filter_cv,
            blocksize=blocksize,
            collapse_method=collapse_method,
            max_features=max_features,
        )
    return _ramclust_python_impl(
        input_dir=input_dir,
        output_dir=output_dir,
        file_pattern=file_pattern,
        st=st,
        sr=sr,
        maxt=maxt,
        deep_split=deep_split,
        min_module_size=min_module_size,
        cor_method=cor_method,
        linkage_method=linkage_method,
        normalize_method=normalize_method,
        qc_tag=qc_tag,
        blank_tag=blank_tag,
        cv_threshold=cv_threshold,
        feature_filter_blanks=feature_filter_blanks,
        feature_filter_cv=feature_filter_cv,
        blocksize=blocksize,
        collapse_method=collapse_method,
        max_features=max_features,
    )


def _ramclust_build_outputs(
    output_dir: str,
    input_dir: str,
    cluster_df: pd.DataFrame,
    compound_intensities: pd.DataFrame,
    n_features_input: int,
    kept_n: int,
    n_clusters: int,
    n_unclustered: int,
    n_regular: int,
    n_qc: int,
    n_blank: int,
    st: float,
    sr: float,
    maxt: float,
    deep_split: int,
    min_module_size: int,
    cor_method: str,
    linkage_method: str,
    t_start: float,
    implementation: str = "python-heuristic",
    compound_metadata: Optional[pd.DataFrame] = None,
) -> None:
    """
    由聚类结果生成 RAMClust 契约输出文件（Python 回退与 R 适配器共用）：
      - ramclust_clusters.csv            聚类分配表
      - ramclust_compounds.csv           官方 cluster 元数据
      - ramclust_compound_intensities.csv 化合物 × 样本强度矩阵
      - ramclust_summary.txt             统计摘要

    契约文件名与列结构保持与抽取前完全一致，保证下游消费方不受影响。
    cluster 列约定：-1 表示未聚类（与抽取前 Python 回退一致），≥1 表示聚类编号。
    注：feature_table_filtered.csv 仅属 CAMERA 契约（step6_missing_value_imputation
    L20-28 视为 CAMERA-only），RAMClust 不产出该文件，避免下游误消费。
    """
    # 保留旧列同时增加 RAMClustR 官方对象字段名。
    cluster_df = cluster_df.copy()
    if "xcmsOrd" not in cluster_df.columns:
        cluster_df["xcmsOrd"] = np.arange(1, len(cluster_df) + 1)
    if "fmz" not in cluster_df.columns:
        cluster_df["fmz"] = cluster_df["mz"]
    if "frt" not in cluster_df.columns:
        cluster_df["frt"] = cluster_df["rt"]
    if "featclus" not in cluster_df.columns:
        cluster_df["featclus"] = pd.to_numeric(
            cluster_df["cluster"], errors="coerce"
        ).fillna(-1).astype(int).clip(lower=0)

    cluster_csv = os.path.join(output_dir, "ramclust_clusters.csv")
    cluster_df.to_csv(cluster_csv, index=False)
    print(f"      ✅ 聚类分配: {cluster_csv}")

    if compound_metadata is None:
        compound_rows = []
        for cid in sorted(c for c in cluster_df["featclus"].unique() if c > 0):
            members = cluster_df[cluster_df["featclus"] == cid]
            cmpd = f"C{int(cid):04d}"
            rt_values = pd.to_numeric(members["frt"], errors="coerce")
            compound_rows.append({
                "cmpd": cmpd,
                "ann": cmpd,
                "clrt": rt_values.mean(),
                "clrtsd": rt_values.std(ddof=1) if len(rt_values) > 1 else 0.0,
                "nfeat": len(members),
            })
        compound_metadata = pd.DataFrame(
            compound_rows, columns=["cmpd", "ann", "clrt", "clrtsd", "nfeat"]
        )
    else:
        compound_metadata = compound_metadata[
            ["cmpd", "ann", "clrt", "clrtsd", "nfeat"]
        ].copy()
    compounds_csv = os.path.join(output_dir, "ramclust_compounds.csv")
    compound_metadata.to_csv(compounds_csv, index=False)
    print(f"      ✅ 化合物元数据: {compounds_csv}")

    # 化合物 × 样本强度矩阵（n_clusters=0 时为空表，跳过写出）
    if compound_intensities is not None and len(compound_intensities) > 0:
        comp_int_csv = os.path.join(output_dir, "ramclust_compound_intensities.csv")
        compound_intensities.to_csv(comp_int_csv)
        print(f"      ✅ 化合物强度矩阵: {comp_int_csv}")
        spectra_csv = os.path.join(output_dir, "ramclust_compound_spectra.csv")
        if not os.path.isfile(spectra_csv):
            # The R adapter shares this writer but did not emit the coordinate
            # sidecar produced by the Python engine. Use actual cluster members.
            coordinates = []
            positive = sorted(c for c in cluster_df["featclus"].unique() if c > 0)
            if len(positive) != len(compound_metadata):
                raise ValueError("RAMClust 化合物与聚类映射不完整，无法导出坐标")
            for cid, compound in zip(positive, compound_metadata["cmpd"]):
                members = cluster_df[cluster_df["featclus"] == cid]
                main = members[members["is_main_peak"].astype(bool)] if "is_main_peak" in members else members.iloc[:0]
                coordinates.append({
                    "compound": str(compound), "mz_med": members["fmz"].median(),
                    "rt_med": members["frt"].median(),
                    "main_peak_mz": main["fmz"].iloc[0] if len(main) else members["fmz"].median(),
                    "main_peak_rt": main["frt"].iloc[0] if len(main) else members["frt"].median(),
                })
            pd.DataFrame(coordinates).to_csv(spectra_csv, index=False)

    # 摘要
    t_elapsed = time.time() - t_start
    n_samples = n_regular + n_qc + n_blank
    similarity_mode = "rt-only" if n_samples < 5 else "rt+correlation"
    implementation_note = (
        "Python heuristic（非官方 RAMClustR 等价实现）"
        if implementation == "python-heuristic"
        else "official RAMClustR"
    )
    summary_lines = [
        "=" * 60,
        "  RAMClust Feature Clustering — 统计摘要",
        "=" * 60,
        f"  输入目录: {input_dir}",
        f"  样本数: {n_regular} 实验 + {n_qc} QC + {n_blank} 空白",
        f"  原始特征数: {n_features_input}",
        f"  过滤后特征数: {kept_n}",
        f"  聚类数: {n_clusters}",
        f"  未聚类特征数: {n_unclustered}",
        f"  聚类缩减率: {100*n_clusters/max(kept_n,1):.1f}% "
        f"(从 {kept_n} 个特征 → {n_clusters} 个化合物)",
        f"  实现: {implementation} — {implementation_note}",
        f"  相似性模式: {similarity_mode}",
        f"  参数: st={st}s, sr={sr}, maxt={maxt}s, deep_split={deep_split}, "
        f"min_module_size={min_module_size}",
        f"       cor_method={cor_method}, linkage={linkage_method}",
        f"  运行时间: {t_elapsed:.1f} 秒",
        "",
    ]
    summary_lines.append("=" * 60)

    summary_out = os.path.join(output_dir, "ramclust_summary.txt")
    with open(summary_out, "w", encoding="utf-8") as f:
        f.write("\n".join(summary_lines))
    for line in summary_lines:
        print(line)


def _ramclust_r_script(
    st: float,
    sr: float,
    maxt: Optional[float],
    deep_split: bool,
    blocksize: int,
    min_module_size: int,
    linkage_method: str,
    cor_method: str,
    normalize_method: str,
) -> str:
    """生成 RAMClustR ramclustR() 调用 R 脚本（仿 src/tools/XCMS.py 的 f-string 风格）。

    脚本读 ms CSV（行=样本、首列样本名、特征列名 "<mz>_<rt>"，由 Python 端构造），
    调官方 ramclustR() 并 write.csv 产出两份 raw 表：
      - 特征级聚类结果（feature_name/mz/rt/featclus/clrt/clrtsd/nfeat + 逐样本 MSdata）
      - SpecAbund 化合物 × 样本强度表

    参照 T0.4 探针结论（RAMClustR 1.3.4）:
    - ms 形参是 CSV 文件路径；st 必填；maxt 传 "NA" 时映射为 NULL（R 默认 100*st）。
    - 返回对象无 $clrs；簇大小用 table(featclus[featclus!=0]) 自行统计（官方 nfeat
      有 [2:max] 索引错误，跳过簇 1，不可靠）；clrtsd 偶发 off-by-one，用 c(x, NA) 对齐。
    - ExpDes 用 defineExperiment(force.skip=TRUE) 编程生成，避免交互提示。
    """
    return f'''{_r_libpaths_prefix()}
suppressMessages(library(RAMClustR))
options(warn = -1)

args <- commandArgs(trailingOnly = TRUE)
ms_csv <- args[1]
out_clusters_csv <- args[2]
out_specabund_csv <- args[3]
st <- as.numeric(args[4])
sr <- as.numeric(args[5])
maxt_arg <- args[6]
deep_split <- as.logical(args[7])
blocksize <- as.integer(args[8])
min_module_size <- as.integer(args[9])
linkage <- args[10]
cor_method <- args[11]
normalize <- args[12]

expdes <- defineExperiment(force.skip = TRUE)

rc <- ramclustR(
  ms = ms_csv,
  st = st,
  sr = sr,
  maxt = if (identical(maxt_arg, "NA")) NULL else as.numeric(maxt_arg),
  deepSplit = deep_split,
  blocksize = blocksize,
  collapse = TRUE,
  mspout = FALSE,
  ExpDes = expdes,
  normalize = normalize,
  minModuleSize = min_module_size,
  linkage = linkage,
  cor.method = cor_method,
  cor.use = "pairwise.complete.obs",
  rt.only.low.n = TRUE,
  replace.zeros = TRUE
)

featnames <- rc$featnames
featclus <- as.integer(rc$featclus)
nfeat <- length(featclus)
ncl <- length(rc$clrt)
xcms_ord <- if (is.null(rc$xcmsOrd) || length(rc$xcmsOrd) != nfeat) seq_len(nfeat) else rc$xcmsOrd
cmpd_vec <- if (is.null(rc$cmpd)) sprintf("C%04d", seq_len(ncl)) else as.character(rc$cmpd)
ann_vec <- if (is.null(rc$ann)) cmpd_vec else as.character(rc$ann)

# ---- 簇统计：clrt / clrtsd（对齐）/ nfeat（自行统计，官方 nfeat 有索引错误）----
clrt_vec <- rc$clrt
clrtsd_vec <- if (length(rc$clrtsd) == ncl) rc$clrtsd else c(rc$clrtsd, rep(NA_real_, ncl - length(rc$clrtsd)))
size_vec <- rep(NA_integer_, ncl)
fc_labs <- as.integer(names(table(featclus[featclus != 0])))
fc_counts <- as.integer(table(featclus[featclus != 0]))
for (k in seq_along(fc_labs)) {{
  if (fc_labs[k] >= 1 && fc_labs[k] <= ncl) size_vec[fc_labs[k]] <- fc_counts[k]
}}

fn_split <- strsplit(featnames, "_")
feat_mz <- sapply(fn_split, function(x) as.numeric(x[1]))
feat_rt <- sapply(fn_split, function(x) as.numeric(x[2]))

cl_df <- data.frame(
  feature_name = featnames,
  xcmsOrd = xcms_ord,
  fmz = feat_mz,
  frt = feat_rt,
  mz = feat_mz,
  rt = feat_rt,
  featclus = featclus,
  cmpd = cmpd_vec[pmax(featclus, 1L)],
  ann = ann_vec[pmax(featclus, 1L)],
  clrt = clrt_vec[pmax(featclus, 1L)],
  clrtsd = clrtsd_vec[pmax(featclus, 1L)],
  nfeat = size_vec[pmax(featclus, 1L)],
  stringsAsFactors = FALSE
)
cl_df$clrt[featclus == 0] <- NA
cl_df$clrtsd[featclus == 0] <- NA
cl_df$nfeat[featclus == 0] <- NA
cl_df$cmpd[featclus == 0] <- NA
cl_df$ann[featclus == 0] <- NA

# ---- 附加归一化后 MSdata（行=样本、列=特征 → 转置为 特征×样本，列名=样本名，供主峰推断）----
msdata <- rc$MSdata
if (is.null(msdata)) {{
  msdata <- matrix(0.0, nrow = length(rc$sample_names), ncol = nfeat)
}}
ms_df <- as.data.frame(t(msdata), stringsAsFactors = FALSE)
names(ms_df) <- rc$sample_names
cl_out <- cbind(cl_df, ms_df)
write.csv(cl_out, out_clusters_csv, row.names = FALSE)
cat(sprintf("featclus %d features, %d clusters -> %s\\n", nfeat, ncl, out_clusters_csv))

# ---- SpecAbund：行=样本、列=簇 → 转置为 簇×样本（首列 compound）----
spec <- rc$SpecAbund
if (!is.null(spec)) {{
  spec_df <- as.data.frame(t(spec), stringsAsFactors = FALSE)
  names(spec_df) <- rc$sample_names
  cmpd <- if (is.null(rc$cmpd)) sprintf("C%04d", seq_len(ncol(spec))) else rc$cmpd
  spec_df <- cbind(compound = as.character(cmpd), spec_df)
  write.csv(spec_df, out_specabund_csv, row.names = FALSE)
  cat(sprintf("SpecAbund %d x %d -> %s\\n", nrow(spec_df), ncol(spec_df), out_specabund_csv))
}}
'''


def _ramclust_r_impl(
    input_dir: str,
    output_dir: str,
    file_pattern: str = "*.csv",
    st: float = 5.0,
    sr: float = 0.5,
    maxt: float = 2.0,
    deep_split: int = 2,
    min_module_size: int = 2,
    cor_method: str = "pearson",
    linkage_method: str = "average",
    normalize_method: str = "none",
    qc_tag: Optional[str] = "QC",
    blank_tag: Optional[str] = "Blank",
    cv_threshold: float = 0.3,
    feature_filter_blanks: bool = True,
    feature_filter_cv: bool = True,
    blocksize: int = 2000,
    collapse_method: str = "max",
    max_features: int = 8000,
):
    """
    RAMClustR R 适配器（engine="r"）。

    生成仿 src/tools/XCMS.py 的 R 脚本：Python 端把对齐特征表（宽表）转置构造
    ms CSV（行=样本、首列样本名、特征列名 "<mz>_<rt>"，mz 6 位 / rt 4 位小数，
    对应 T0.4 探针格式），调官方 ramclustR()，write.csv 产出
    _ramclust_clusters_raw.csv 与 _ramclust_specabund_raw.csv，经 _run_rscript
    执行后解析回 Python，再与 Python 回退共用 _ramclust_build_outputs 生成契约输出。

    注意（与 Python 回退的差异）:
    - 样本数 < 3 时 R 路径不可用（RAMClustR 相关性计算用 cor()，需 ≥3 样本，
      见 T0.4 探针），降级 Python 回退实现；样本数 3-4 时 R 默认
      rt.only.low.n=TRUE 仅用 rt 相似度聚类（官方默认，无需额外处理）。
    - qc_tag/blank_tag/cv_threshold/feature_filter_blanks/feature_filter_cv/
      max_features 为 Python 回退的预处理参数，R 版不参与：RAMClustR 对 ms
      传入的全部特征直接聚类，不做空白/CV 预过滤。
    - collapse_method 为 Python 回退的谱图整合方法，R 版用官方 collapse=TRUE
      的 SpecAbund（内置整合），两者数值口径不同。
    - st/maxt 与输入 RT 均以秒为单位；R 端无需再换算。
    - deep_split 保持 0-4 整数兼容：0 映射为 R deepSplit=FALSE，1-4 映射为 TRUE。
    - normalize_method 直接透传为 normalize（none/TIC/quantile 与 R 一致）。
    - blocksize 透传为 R 的 blocksize（分块聚类块大小）。
    """
    print(f"\n[RAMClust/R] 开始冗余特征过滤（R 引擎）...")
    print(f"  输入目录: {input_dir}")
    print(f"  参数: st={st}, sr={sr}, maxt={maxt}, deep_split={deep_split}, "
          f"min_module_size={min_module_size}, blocksize={blocksize}")
    print(f"       cor_method={cor_method}, linkage={linkage_method}, "
          f"normalize={normalize_method}")

    t_start = time.time()

    if not os.path.isdir(input_dir):
        raise FileNotFoundError(f"输入目录不存在: {input_dir}")
    os.makedirs(output_dir, exist_ok=True)

    # ---- 1. 读取对齐特征表（宽表）----
    ft, sample_cols = _camera_load_wide_table(input_dir, file_pattern)
    if not sample_cols:
        raise RuntimeError(f"[RAMClust/R] 特征表未识别到样本强度列: {ft.columns.tolist()}")
    nsamp = len(sample_cols)
    n_features = len(ft)
    print(f"  特征数: {n_features}, 样本数: {nsamp}")

    if nsamp < 3:
        print(f"  ℹ️ 样本数 < 3，R 路径不可用（RAMClustR 相关性计算需 ≥3 样本），"
              f"降级 Python 回退实现")
        return _ramclust_python_impl(
            input_dir=input_dir,
            output_dir=output_dir,
            file_pattern=file_pattern,
            st=st,
            sr=sr,
            maxt=maxt,
            deep_split=deep_split,
            min_module_size=min_module_size,
            cor_method=cor_method,
            linkage_method=linkage_method,
            normalize_method=normalize_method,
            qc_tag=qc_tag,
            blank_tag=blank_tag,
            cv_threshold=cv_threshold,
            feature_filter_blanks=feature_filter_blanks,
            feature_filter_cv=feature_filter_cv,
            blocksize=blocksize,
            collapse_method=collapse_method,
            max_features=max_features,
        )

    # ---- 2. 构造 ms CSV（行=样本、首列样本名、特征列 mz_rt）----
    mz_str = [f"{float(m):.6f}" for m in ft["mz"]]
    rt_str = [f"{float(r):.4f}" for r in ft["rt_med"]]
    feat_cols = [f"{m}_{r}" for m, r in zip(mz_str, rt_str)]
    n_dup = len(feat_cols) - len(set(feat_cols))
    if n_dup > 0:
        print(f"  ⚠️ 检测到 {n_dup} 个重复 mz_rt 特征列名，R 路径无法构造合法 ms "
              f"输入（RAMClustR 要求列名 <mz>_<rt> 两段式唯一），降级 Python 回退实现")
        return _ramclust_python_impl(
            input_dir=input_dir,
            output_dir=output_dir,
            file_pattern=file_pattern,
            st=st,
            sr=sr,
            maxt=maxt,
            deep_split=deep_split,
            min_module_size=min_module_size,
            cor_method=cor_method,
            linkage_method=linkage_method,
            normalize_method=normalize_method,
            qc_tag=qc_tag,
            blank_tag=blank_tag,
            cv_threshold=cv_threshold,
            feature_filter_blanks=feature_filter_blanks,
            feature_filter_cv=feature_filter_cv,
            blocksize=blocksize,
            collapse_method=collapse_method,
            max_features=max_features,
        )

    ms_values = ft[sample_cols].apply(pd.to_numeric, errors="coerce").to_numpy(dtype=float)
    ms_df = pd.DataFrame(ms_values.T, columns=feat_cols)
    ms_df.insert(0, "sample", sample_cols)

    # ---- 3. 生成并执行 R 脚本 ----
    raw_csv = os.path.join(output_dir, "_ramclust_clusters_raw.csv")
    specabund_csv = os.path.join(output_dir, "_ramclust_specabund_raw.csv")
    tmpdir = tempfile.mkdtemp(prefix="ramclust_r_input_")
    try:
        ms_csv = os.path.join(tmpdir, "ramclust_ms.csv")
        ms_df.to_csv(ms_csv, index=False)
        r_script = _ramclust_r_script(
            st=st,
            sr=sr,
            maxt=maxt,
            deep_split=bool(deep_split),
            blocksize=blocksize,
            min_module_size=min_module_size,
            linkage_method=linkage_method,
            cor_method=cor_method,
            normalize_method=normalize_method,
        )
        _run_rscript(
            r_script,
            ms_csv, raw_csv, specabund_csv,
            str(st), str(sr), ("NA" if maxt is None else str(maxt)),
            str(bool(deep_split)).upper(),
            str(blocksize), str(min_module_size),
            linkage_method, cor_method, normalize_method,
        )
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)

    if not os.path.isfile(raw_csv):
        raise RuntimeError(f"[RAMClust/R] R 脚本未产出 {raw_csv}")

    # ---- 4. 解析聚类结果，映射回 feature_id ----
    raw = pd.read_csv(raw_csv)
    _RAW_BASE = {
        "feature_name", "xcmsOrd", "fmz", "frt", "mz", "rt", "featclus",
        "cmpd", "ann", "clrt", "clrtsd", "nfeat",
    }
    ms_cols = [c for c in raw.columns if c not in _RAW_BASE]

    # 按 mz_rt 键映射回原始 feature_id（键由同一 sprintf 规则构造，精确匹配）
    ft_ids = ft["feature_id"].astype(str).tolist()
    key_to_fid = {}
    for i, row in ft.iterrows():
        key = f"{float(row['mz']):.6f}_{float(row['rt_med']):.4f}"
        key_to_fid[key] = ft_ids[i]

    feature_ids = []
    n_unmapped = 0
    for i, fn in enumerate(raw["feature_name"].astype(str)):
        fid = key_to_fid.get(fn)
        if fid is None:
            n_unmapped += 1
            fid = f"UNMAPPED_{i}"
        feature_ids.append(fid)
    if n_unmapped:
        print(f"  ⚠️ {n_unmapped} 个特征未映射回 feature_id（按行序标记 UNMAPPED_*）")

    featclus_arr = raw["featclus"].astype(int).to_numpy()
    # featclus 0（未聚类/单例）→ -1，与 Python 回退的 cluster 约定一致
    clusters = np.where(featclus_arr == 0, -1, featclus_arr)
    n_clusters = len(set(featclus_arr.tolist()) - {0})
    n_unclustered = int(np.sum(featclus_arr == 0))

    fid_to_ord = {fid: i + 1 for i, fid in enumerate(ft_ids)}
    raw_mz_col = "fmz" if "fmz" in raw.columns else "mz"
    raw_rt_col = "frt" if "frt" in raw.columns else "rt"
    cluster_df = pd.DataFrame({
        "feature_id": feature_ids,
        "xcmsOrd": (
            pd.to_numeric(raw["xcmsOrd"], errors="coerce").fillna(0).astype(int)
            if "xcmsOrd" in raw.columns
            else [fid_to_ord.get(fid, 0) for fid in feature_ids]
        ),
        "fmz": pd.to_numeric(raw[raw_mz_col], errors="coerce"),
        "frt": pd.to_numeric(raw[raw_rt_col], errors="coerce"),
        "featclus": featclus_arr,
        "mz": pd.to_numeric(raw[raw_mz_col], errors="coerce"),
        "rt": pd.to_numeric(raw[raw_rt_col], errors="coerce"),
        "cluster": clusters,
        "is_main_peak": False,
    })

    # 分子离子推断 (findMain)：聚类内最高 (m/z 秩 + 总强度秩) 者为主峰
    if ms_cols:
        mz_vals = pd.to_numeric(raw["mz"], errors="coerce").to_numpy(dtype=float)
        total_int = raw[ms_cols].apply(pd.to_numeric, errors="coerce") \
            .fillna(0.0).sum(axis=1).to_numpy(dtype=float)
        for cid in range(1, int(clusters.max()) + 1):
            members = np.where(clusters == cid)[0]
            if len(members) == 0:
                continue
            mz_rank = np.argsort(np.argsort(mz_vals[members]))
            int_rank = np.argsort(np.argsort(total_int[members]))
            best = members[np.argmax(mz_rank + int_rank)]
            cluster_df.loc[best, "is_main_peak"] = True

    # ---- 5. 化合物 × 样本强度（SpecAbund）----
    comp_int_df = pd.DataFrame()
    if os.path.isfile(specabund_csv):
        spec = pd.read_csv(specabund_csv)
        if "compound" in spec.columns and len(spec) > 0:
            comp_int_df = spec.set_index("compound")
            num_cols = [c for c in comp_int_df.columns
                        if pd.api.types.is_numeric_dtype(comp_int_df[c])]
            comp_int_df = comp_int_df[num_cols]
            comp_int_df.index.name = "compound"

    compound_rows = []
    positive_clusters = sorted(set(featclus_arr.tolist()) - {0})
    for pos, cid in enumerate(positive_clusters):
        members = raw[featclus_arr == cid]
        fallback_cmpd = (
            str(comp_int_df.index[pos]) if pos < len(comp_int_df.index) else f"C{cid:04d}"
        )
        cmpd = (
            str(members["cmpd"].dropna().iloc[0])
            if "cmpd" in members and not members["cmpd"].dropna().empty
            else fallback_cmpd
        )
        ann = (
            str(members["ann"].dropna().iloc[0])
            if "ann" in members and not members["ann"].dropna().empty
            else cmpd
        )
        rt_values = pd.to_numeric(members[raw_rt_col], errors="coerce")
        compound_rows.append({
            "cmpd": cmpd,
            "ann": ann,
            "clrt": (
                pd.to_numeric(members["clrt"], errors="coerce").dropna().iloc[0]
                if "clrt" in members and not pd.to_numeric(
                    members["clrt"], errors="coerce"
                ).dropna().empty else rt_values.mean()
            ),
            "clrtsd": (
                pd.to_numeric(members["clrtsd"], errors="coerce").dropna().iloc[0]
                if "clrtsd" in members and not pd.to_numeric(
                    members["clrtsd"], errors="coerce"
                ).dropna().empty
                else (rt_values.std(ddof=1) if len(rt_values) > 1 else 0.0)
            ),
            "nfeat": len(members),
        })
    compound_metadata = pd.DataFrame(
        compound_rows, columns=["cmpd", "ann", "clrt", "clrtsd", "nfeat"]
    )

    # ---- 6. 契约输出（与 Python 回退共用）----
    _ramclust_build_outputs(
        output_dir=output_dir,
        input_dir=input_dir,
        cluster_df=cluster_df,
        compound_intensities=comp_int_df,
        n_features_input=n_features,
        kept_n=n_features,
        n_clusters=n_clusters,
        n_unclustered=n_unclustered,
        n_regular=nsamp,
        n_qc=0,
        n_blank=0,
        st=st,
        sr=sr,
        maxt=maxt,
        deep_split=deep_split,
        min_module_size=min_module_size,
        cor_method=cor_method,
        linkage_method=linkage_method,
        t_start=t_start,
        implementation="official-r",
        compound_metadata=compound_metadata,
    )

    print(f"\n✅ [RAMClust/R] 冗余特征过滤完成!")

    if n_clusters == 0:
        print(f"\n⚠️  警告: 未产生任何聚类。建议:")
        print(f"    - 降低 min_module_size (当前 {min_module_size}) → 尝试 1")
        print(f"    - 调整 deep_split (当前 {deep_split}) → 尝试 3-4")
        print(f"    - 增大 st (当前 {st}) → 尝试 10")
        print(f"    - 增大 maxt (当前 {maxt}) → 尝试 5-10")


def _ramclust_python_impl(
    input_dir: str,
    output_dir: str,
    file_pattern: str = "*.csv",
    st: float = 5.0,
    sr: float = 0.5,
    maxt: float = 2.0,
    deep_split: int = 2,
    min_module_size: int = 2,
    cor_method: str = "pearson",
    linkage_method: str = "average",
    normalize_method: str = "none",
    qc_tag: Optional[str] = "QC",
    blank_tag: Optional[str] = "Blank",
    cv_threshold: float = 0.3,
    feature_filter_blanks: bool = True,
    feature_filter_cv: bool = True,
    blocksize: int = 2000,
    collapse_method: str = "max",
    max_features: int = 8000,
):
    """
    Python 回退实现（R 包不可用时使用）。

    基于 RAMClust 算法对跨样本峰表进行特征聚类，识别源自同一化合物的冗余信号。

    RAMClust 的核心功能:
    1. 相似性矩阵构建 — 结合 RT 相似性和跨样本强度相关性
    2. 层次聚类 — 将特征分组为"化合物"谱图
    3. 动态树切割 — 自动确定聚类数量
    4. 空白过滤 — 移除在空白样本中丰度过高的特征
    5. QC-CV 过滤 — 移除在 QC 样本中变异过大的特征
    6. 谱图整合 — 将聚类内特征的丰度合并为单个"化合物"的强度向量

    算法流程:
    1. 加载并合并多个样本的峰表 → 构建特征 × 样本的强度矩阵
    2. 缺失值填充 (可选: 1/2 最小强度法)
    3. 空白过滤 — 如果样本强度 < blank_tag 样本强度的 3 倍，则移除
    4. QC-CV 过滤 — 移除在 QC 样本中 CV > cv_threshold 的特征
    5. 归一化 (可选: TIC, quantile, batch.qc)
    6. 样本数 < 5 时仅计算 RT 相似性；否则计算 RT + 正相关相似性
    7. 联合相似性 → 距离矩阵 → 层次聚类
    8. 动态树切割 → 聚类分配
    9. 谱图整合 → 每个聚类的定量值
    10. 分子离子推断 → 标记最可能的分子离子特征

    特点:
    - 完全数据驱动，不依赖加合物规则表
    - 同时利用色谱和质谱信息
    - 支持 QC 样本的 CV 过滤和空白过滤
    - 适合 GC-MS 和 LC-MS 数据

    参考:
        Broeckling et al. "RAMClust: A Novel Feature Clustering Method..."
        Analytical Chemistry, 2014, 86(14), 6812–6817.

    Parameters
    ----------
    input_dir : str
        输入目录，包含各样本的峰表 CSV 文件。
        每个 CSV 至少包含: feature_id, mz, rt, 以及各样本的 intensity 列。
        注意：需要多样本数据来进行相关性计算。
    output_dir : str
        输出目录。
    file_pattern : str, default="*.csv"
        峰表 CSV 文件匹配模式。
    st : float, default=5.0
        RT 相似性衰减因子 (sigma_t)，单位为秒。值越大，RT 差异的影响越小。
        典型范围: 1.5–10。
    sr : float, default=0.5
        相关性在联合距离中的权重 (0–1)。
        sr=1 表示只使用 RT 相似性，sr=0 表示只使用相关性。
    maxt : float, default=2.0
        最大 RT 差异 (秒)。超过此值的特征对相似性直接设为 0。
    deep_split : int, default=2
        动态树切割的深度 (0–4)。值越大，产生的聚类越多越细。
        0: 不切割 (所有特征一类), 4: 最细粒度。
    min_module_size : int, default=2
        最小聚类大小。小于此值的聚类将被丢弃。
    cor_method : str, default="pearson"
        相关性方法: "pearson" 或 "spearman"。
        pearson: 线性相关，spearman: 秩相关 (对异常值更稳健)。
    linkage_method : str, default="average"
        层次聚类链接方法: "average", "complete", "single", "ward"。
    normalize_method : str, default="none"
        归一化方法: "none", "TIC", "quantile"。
        TIC: 每个样本除以该样本的总离子流。
        quantile: 分位数归一化 (使各样本的强度分布一致)。
    qc_tag : str, optional
        QC 样本的标签 (用于通过样本名识别 QC 样本)。
    blank_tag : str, optional
        空白样本的标签 (用于通过样本名识别空白样本)。
    cv_threshold : float, default=0.3
        QC 样本中 CV 的阈值 (0–1)。CV > 此值的特征被过滤。
    feature_filter_blanks : bool, default=True
        是否启用空白过滤。
    feature_filter_cv : bool, default=True
        是否启用 QC-CV 过滤。
    blocksize : int, default=2000
        分块大小。相似性矩阵按 blocksize × blocksize 分块计算，
        避免一次性分配 N×N 矩阵导致内存溢出。
    collapse_method : str, default="max"
        谱图整合方法: "max" (最大值), "sum" (总和), "mean" (均值),
        "median" (中位数), "apex" (最高强度特征)。
    max_features : int, default=8000
        最大特征数。当过滤后特征数超过此值时，按总强度排序保留
        top-N 个最强特征，避免 O(N²) 内存爆炸。
        8000 个特征约需 256 MB 内存用于 condensed 距离矩阵，
        15000 约需 900 MB。根据可用内存调整。

    Outputs
    -------
    {output_dir}/
    ├── feature_intensity_matrix.csv     — 特征 × 样本强度矩阵
    ├── ramclust_clusters.csv            — 聚类分配表
    ├── ramclust_compound_spectra.csv    — 整合后的化合物谱
    ├── ramclust_compound_intensities.csv— 化合物 × 样本强度矩阵
    ├── ramclust_cluster_summary.csv     — 聚类统计
    ├── ramclust_filtered_features.csv   — 被过滤的特征列表
    └── ramclust_summary.txt             — 统计摘要
    """
    print(f"\n[RAMClust] 开始基于分析行为相似性的特征聚类...")
    print(f"  输入目录: {input_dir}")
    print(f"  参数: st={st}s, sr={sr}, maxt={maxt}s, deep_split={deep_split}, "
          f"min_module_size={min_module_size}")
    print(f"       cor_method={cor_method}, linkage={linkage_method}, "
          f"normalize={normalize_method}")

    t_start = time.time()

    if not os.path.isdir(input_dir):
        raise FileNotFoundError(f"输入目录不存在: {input_dir}")

    os.makedirs(output_dir, exist_ok=True)

    # ============================================
    # Step 1: 加载峰表并构建特征 × 样本矩阵
    # ============================================
    print(f"  [1/8] 加载峰表并构建强度矩阵...")

    peak_tables = _load_peak_tables_from_dir(input_dir, file_pattern)

    # 识别样本类型
    sample_names = list(peak_tables.keys())
    qc_samples = [s for s in sample_names if qc_tag and qc_tag.lower() in s.lower()] if qc_tag else []
    blank_samples = [s for s in sample_names if blank_tag and blank_tag.lower() in s.lower()] if blank_tag else []
    regular_samples = [s for s in sample_names if s not in qc_samples and s not in blank_samples]

    print(f"      样本: {len(regular_samples)} 实验 + {len(qc_samples)} QC + {len(blank_samples)} 空白")

    # 构建统一特征列表 (基于 m/z + RT)
    all_features = {}  # (mz_rounded, rt_rounded) -> {mz, rt, intensities_per_sample}
    feature_metadata = []

    # 容差参数
    mz_tol = 0.01  # Da — 跨样本峰匹配的 m/z 容差
    rt_tol = 5.0   # 秒 — 跨样本峰匹配的 RT 容差

    for sample_name, df in peak_tables.items():
        for _, row in df.iterrows():
            mz_rounded = round(row["mz"] / mz_tol) * mz_tol
            rt_rounded = round(row["rt"] / rt_tol) * rt_tol
            key = (mz_rounded, rt_rounded)

            if key not in all_features:
                all_features[key] = {
                    "mz": row["mz"],
                    "rt": row["rt"],
                    "intensities": {},
                }
                if "feature_id" in row and pd.notna(row["feature_id"]):
                    all_features[key]["feature_id"] = row["feature_id"]

            all_features[key]["intensities"][sample_name] = row.get("intensity", 0)

    # 转换为矩阵
    feature_ids = list(all_features.keys())
    n_features = len(feature_ids)
    all_sample_order = regular_samples + qc_samples + blank_samples

    print(f"      合并后共有 {n_features} 个唯一特征")

    if n_features < min_module_size:
        print(f"  ⚠️ 特征数 ({n_features}) < min_module_size ({min_module_size})，"
              f"无法进行聚类")
        # 仍输出空结果
        empty_df = pd.DataFrame(columns=["feature_id", "mz", "rt", "cluster", "is_main_peak"])
        empty_df.to_csv(os.path.join(output_dir, "ramclust_clusters.csv"), index=False)
        return

    # 构建强度矩阵
    intensity_matrix = np.zeros((n_features, len(all_sample_order)))
    mz_array = np.zeros(n_features)
    rt_array = np.zeros(n_features)

    for i, key in enumerate(feature_ids):
        mz_array[i] = all_features[key]["mz"]
        rt_array[i] = all_features[key]["rt"]
        for j, sample in enumerate(all_sample_order):
            intensity_matrix[i, j] = all_features[key]["intensities"].get(sample, 0)

    # 保存特征 × 样本矩阵
    matrix_df = pd.DataFrame(
        intensity_matrix,
        index=[all_features[k].get("feature_id", f"F_{i + 1:05d}") for i, k in enumerate(feature_ids)],
        columns=all_sample_order,
    )
    matrix_df.index.name = "feature_id"
    # 添加 m/z 和 RT
    matrix_df.insert(0, "rt", rt_array)
    matrix_df.insert(0, "mz", mz_array)
    matrix_csv = os.path.join(output_dir, "feature_intensity_matrix.csv")
    matrix_df.to_csv(matrix_csv)
    print(f"      ✅ 强度矩阵: {matrix_csv} ({n_features} × {len(all_sample_order)})")

    # ============================================
    # Step 2: 缺失值填充
    # ============================================
    print(f"  [2/8] 缺失值填充...")

    # 使用 1/2 最小检测强度法填充零值
    filled_matrix = intensity_matrix.copy().astype(np.float64)
    for i in range(n_features):
        nonzero = filled_matrix[i][filled_matrix[i] > 0]
        if len(nonzero) > 0:
            min_val = np.min(nonzero)
            filled_matrix[i][filled_matrix[i] == 0] = min_val / 2.0

    n_filled = np.sum(intensity_matrix == 0)
    print(f"      填充 {n_filled} 个零值 ({100*n_filled/intensity_matrix.size:.1f}%)")

    # ============================================
    # Step 3: 空白过滤 (rc.feature.filter.blanks)
    # ============================================
    keep_mask = np.ones(n_features, dtype=bool)

    if feature_filter_blanks and blank_samples:
        print(f"  [3/8] 空白过滤 (rc.feature.filter.blanks)...")

        blank_cols = [all_sample_order.index(s) for s in blank_samples]
        sample_cols = [all_sample_order.index(s) for s in regular_samples]

        n_blank_filtered = 0
        for i in range(n_features):
            blank_intensity = np.mean(filled_matrix[i, blank_cols]) if blank_cols else 0
            sample_intensity = np.mean(filled_matrix[i, sample_cols]) if sample_cols else 0

            # RAMClust 默认: 样本强度应至少为空白强度的 3 倍
            if sample_intensity < 3 * blank_intensity and blank_intensity > 0:
                keep_mask[i] = False
                n_blank_filtered += 1

        print(f"      过滤 {n_blank_filtered} 个特征 (空白强度过高)")

    # ============================================
    # Step 4: QC-CV 过滤 (rc.feature.filter.cv)
    # ============================================
    if feature_filter_cv and qc_samples:
        print(f"  [4/8] QC-CV 过滤 (rc.feature.filter.cv)...")

        qc_cols = [all_sample_order.index(s) for s in qc_samples]

        n_cv_filtered = 0
        for i in range(n_features):
            if not keep_mask[i]:
                continue
            qc_vals = filled_matrix[i, qc_cols]
            qc_mean = np.mean(qc_vals)
            if qc_mean > 0:
                cv = np.std(qc_vals) / qc_mean
                if cv > cv_threshold:
                    keep_mask[i] = False
                    n_cv_filtered += 1

        print(f"      过滤 {n_cv_filtered} 个特征 (QC-CV > {cv_threshold})")

    # 应用过滤
    filtered_indices = np.where(~keep_mask)[0]
    if len(filtered_indices) > 0:
        filtered_features = pd.DataFrame({
            "feature_id": [all_features[feature_ids[i]].get("feature_id", f"F_{i + 1:05d}")
                          for i in filtered_indices],
            "mz": mz_array[filtered_indices],
            "rt": rt_array[filtered_indices],
            "filter_reason": "blank_or_cv",
        })
        filtered_csv = os.path.join(output_dir, "ramclust_filtered_features.csv")
        filtered_features.to_csv(filtered_csv, index=False)
        print(f"      ✅ 被过滤特征: {filtered_csv}")

    # 只保留通过过滤的特征
    kept_indices = np.where(keep_mask)[0]
    if len(kept_indices) < min_module_size:
        print(f"  ⚠️ 过滤后特征数 ({len(kept_indices)}) < min_module_size，"
              f"无法聚类")
        return

    kept_mz = mz_array[kept_indices]
    kept_rt = rt_array[kept_indices]
    kept_matrix = filled_matrix[kept_indices]
    kept_orig_idx = kept_indices  # 原始 feature_ids 的索引
    kept_n = len(kept_indices)

    print(f"      过滤后保留 {kept_n}/{n_features} 个特征")

    # —— 特征数过多时，按总强度取 top-N ——
    if kept_n > max_features:
        print(f"      ⚠️ 特征数 {kept_n} 超过 max_features={max_features}，按总强度取 top-{max_features}")
        total_intensities = kept_matrix.sum(axis=1)
        top_indices = np.argsort(total_intensities)[::-1][:max_features]
        kept_mz = kept_mz[top_indices]
        kept_rt = kept_rt[top_indices]
        kept_matrix = kept_matrix[top_indices]
        kept_orig_idx = kept_orig_idx[top_indices]
        kept_n = len(top_indices)
        print(f"      缩减至 {kept_n} 个特征")

    # ============================================
    # Step 5: 归一化 (可选)
    # ============================================
    print(f"  [5/8] 归一化 ({normalize_method})...")

    if normalize_method == "TIC":
        sample_sums = kept_matrix.sum(axis=0)
        sample_sums[sample_sums == 0] = 1.0
        norm_matrix = kept_matrix / sample_sums * np.mean(sample_sums)
        print(f"      TIC 归一化完成")
    elif normalize_method == "quantile":
        from scipy.interpolate import interp1d
        norm_matrix = np.zeros_like(kept_matrix)
        ref_dist = np.sort(kept_matrix[:, 0])
        for j in range(kept_matrix.shape[1]):
            sorted_col = np.sort(kept_matrix[:, j])
            f_interp = interp1d(
                np.linspace(0, 1, len(sorted_col)), sorted_col,
                fill_value="extrapolate"
            )
            norm_matrix[:, j] = f_interp(np.linspace(0, 1, len(ref_dist)))
        print(f"      quantile 归一化完成")
    else:
        norm_matrix = kept_matrix
        print(f"      跳过归一化")

    # ============================================
    # Step 6: 分块计算 condensed 距离矩阵 (避免 N×N 全矩阵)
    # ============================================
    print(f"  [6/8] 分块计算 condensed 距离矩阵 ({kept_n} 个特征)...")

    rt_only = norm_matrix.shape[1] < 5
    normed = None
    if rt_only:
        print("      样本数 < 5：严格使用 RT-only，不计算跨样本相关性")
    else:
        # 仅在样本数足够时预计算每行标准化后的数据。
        if cor_method == "pearson":
            centered = norm_matrix - norm_matrix.mean(axis=1, keepdims=True)
        else:
            ranked = np.zeros_like(norm_matrix)
            for i in range(kept_n):
                ranked[i] = np.argsort(np.argsort(norm_matrix[i])).astype(np.float64)
            centered = ranked - ranked.mean(axis=1, keepdims=True)

        norms = np.sqrt((centered ** 2).sum(axis=1))
        norms[norms == 0] = 1.0
        normed = centered / norms[:, np.newaxis]  # (kept_n, n_samples)

    # 直接构建 condensed 距离数组: 大小 = n*(n-1)//2
    condensed_size = kept_n * (kept_n - 1) // 2
    condensed_dist = np.zeros(condensed_size, dtype=np.float32)  # float32 节省一半内存

    def _condensed_idx(i: int, j: int, n: int) -> int:
        """将 (i, j) with i < j 映射到 condensed 索引"""
        return int(n * i - i * (i + 1) // 2 + j - i - 1)

    rt_seconds = kept_rt
    n_blocks = int(np.ceil(kept_n / blocksize))

    # 统计均值用累加器
    rt_sim_sum = 0.0
    cor_sum = 0.0
    pair_count = 0

    for bi in range(n_blocks):
        i_start = bi * blocksize
        i_end = min((bi + 1) * blocksize, kept_n)
        block_i = None if rt_only else normed[i_start:i_end]

        for bj in range(bi, n_blocks):
            j_start = bj * blocksize
            j_end = min((bj + 1) * blocksize, kept_n)
            block_j = None if rt_only else normed[j_start:j_end]

            # —— RT 相似性 (只算这个 block) ——
            rt_diff = np.abs(
                rt_seconds[i_start:i_end, np.newaxis]
                - rt_seconds[np.newaxis, j_start:j_end]
            )
            rt_sim_block = np.exp(-((rt_diff ** 2) / (2 * max(st, 0.01) ** 2)))
            rt_sim_block[rt_diff > maxt] = 0.0

            if rt_only:
                sim_block = rt_sim_block
                cor_block = None
            else:
                cor_block = np.clip(np.dot(block_i, block_j.T), -1, 1)
                # 负相关不是共同来源的正证据，不得通过 abs() 变成高相似度。
                positive_cor = np.maximum(cor_block, 0.0)
                sim_block = (1 - sr) * positive_cor + sr * rt_sim_block
            dist_block = 1.0 - sim_block
            np.clip(dist_block, 0.0, None, out=dist_block)

            # —— 写入 condensed 数组 ——
            bs_i = i_end - i_start
            bs_j = j_end - j_start
            if bi == bj:
                # 同一块内: 只取上三角
                for li in range(bs_i):
                    gi = i_start + li
                    for lj in range(li + 1, bs_j):
                        gj = j_start + lj
                        condensed_dist[_condensed_idx(gi, gj, kept_n)] = dist_block[li, lj]

                # 对角线设为 0 (已在初始化时为零)
                for li in range(bs_i):
                    gi = i_start + li
                    # condensed 中不需要对角线

                # 统计 (上三角)
                tri_mask = np.triu(np.ones((bs_i, bs_j), dtype=bool), k=1)
                rt_sim_sum += rt_sim_block[tri_mask].sum()
                if cor_block is not None:
                    cor_sum += cor_block[tri_mask].sum()
                pair_count += tri_mask.sum()
            else:
                # 跨块: 所有对都写入
                for li in range(bs_i):
                    gi = i_start + li
                    base_idx = _condensed_idx(gi, j_start, kept_n)
                    condensed_dist[base_idx:base_idx + bs_j] = dist_block[li, :]

                rt_sim_sum += rt_sim_block.sum()
                if cor_block is not None:
                    cor_sum += cor_block.sum()
                pair_count += bs_i * bs_j

            # 进度提示
            if (bi * n_blocks + bj) % max(1, (n_blocks * n_blocks) // 20) == 0:
                pct = (bi * n_blocks + bj) / (n_blocks * n_blocks) * 100
                print(f"      进度: {pct:.0f}%", end="\r")

    rt_sim_mean = rt_sim_sum / max(pair_count, 1)
    cor_text = "未计算 (RT-only)" if rt_only else f"{cor_sum / max(pair_count, 1):.3f}"
    print(f"\n      condensed 距离矩阵: {condensed_size / 1e6:.1f}M 对, "
          f"RT相似性均值={rt_sim_mean:.3f}, 相关性均值={cor_text}")

    # ============================================
    # Step 7: 层次聚类 + 动态树切割
    # ============================================
    print(f"  [7/8] 层次聚类与动态树切割...")

    # 层次聚类
    try:
        Z = linkage(condensed_dist, method=linkage_method)
    except Exception as e:
        print(f"  ⚠️ 聚类失败 ({e})，尝试使用 'average' 链接方法")
        Z = linkage(condensed_dist, method="average")

    # 释放 condensed 数组
    del condensed_dist

    # Python 无 dynamicTreeCut；用单调距离阈值保留 0-4 参数兼容。
    # 这避免 deep_split=0 无视距离、无条件返回单一聚类的误导行为。
    cut_height = {0: 0.5, 1: 0.4, 2: 0.3, 3: 0.2, 4: 0.1}[deep_split]
    clusters = fcluster(Z, t=cut_height, criterion="distance")

    # 过滤小聚类
    cluster_ids, cluster_counts = np.unique(clusters, return_counts=True)
    valid_clusters = set(cluster_ids[cluster_counts >= min_module_size])

    # 重新编号
    cluster_map = {c: i + 1 for i, c in enumerate(sorted(valid_clusters))}
    final_clusters = np.array([cluster_map.get(c, -1) for c in clusters])

    n_clusters = len(valid_clusters)
    n_unclustered = np.sum(final_clusters == -1)

    print(f"      聚类结果: {n_clusters} 个聚类, {n_unclustered} 个未聚类特征")

    # ============================================
    # Step 8: 谱图整合 + 分子离子推断
    # ============================================
    print(f"  [8/8] 谱图整合与分子离子推断...")

    # 构建聚类分配表 (使用 kept_orig_idx 映射回原始 feature_ids)
    cluster_rows = []
    for i, orig_idx in enumerate(kept_orig_idx):
        feat_key = feature_ids[orig_idx]
        feat_info = all_features[feat_key]
        cluster_rows.append({
            "feature_id": feat_info.get("feature_id", f"F_{orig_idx + 1:05d}"),
            "xcmsOrd": orig_idx + 1,
            "fmz": kept_mz[i],
            "frt": kept_rt[i],
            "featclus": max(int(final_clusters[i]), 0),
            "mz": kept_mz[i],
            "rt": kept_rt[i],
            "cluster": final_clusters[i],
            "is_main_peak": False,
        })

    cluster_df = pd.DataFrame(cluster_rows)

    # 谱图整合: 对每个聚类，合并成员的强度
    all_sample_cols = [all_sample_order.index(s) for s in regular_samples]
    n_samples = len(all_sample_cols)
    compound_intensities = np.zeros((n_clusters, n_samples))

    for cid in range(1, n_clusters + 1):
        members = np.where(final_clusters == cid)[0]
        if len(members) == 0:
            continue

        member_intensities = norm_matrix[members][:, all_sample_cols]

        if collapse_method == "max":
            compound_intensities[cid - 1] = member_intensities.max(axis=0)
        elif collapse_method == "sum":
            compound_intensities[cid - 1] = member_intensities.sum(axis=0)
        elif collapse_method == "median":
            compound_intensities[cid - 1] = np.median(member_intensities, axis=0)
        elif collapse_method == "apex":
            total_intensities = member_intensities.sum(axis=1)
            apex_idx = np.argmax(total_intensities)
            compound_intensities[cid - 1] = member_intensities[apex_idx]
        else:
            compound_intensities[cid - 1] = member_intensities.mean(axis=0)

    # 分子离子推断 (findMain)
    for cid in range(1, n_clusters + 1):
        members = cluster_df[cluster_df["cluster"] == cid]
        if len(members) == 0:
            continue
        member_indices = members.index

        member_mzs = cluster_df.loc[member_indices, "mz"].values
        member_orig_idx_in_kept = [i for i, c in enumerate(final_clusters) if c == cid]

        total_ints = norm_matrix[member_orig_idx_in_kept].sum(axis=1)
        mz_rank = np.argsort(np.argsort(member_mzs))
        int_rank = np.argsort(np.argsort(total_ints))
        combined_score = mz_rank + int_rank
        main_peak_idx = member_indices[np.argmax(combined_score)]

        cluster_df.loc[main_peak_idx, "is_main_peak"] = True

    # 保存整合后的化合物谱
    compound_specs = []
    for cid in range(1, n_clusters + 1):
        members = cluster_df[cluster_df["cluster"] == cid]
        main_peak = members[members["is_main_peak"]]
        if len(main_peak) > 0:
            main_mz = main_peak["mz"].values[0]
            main_rt = main_peak["rt"].values[0]
        else:
            main_mz = members["mz"].median()
            main_rt = members["rt"].median()

        compound_specs.append({
            "compound": f"C{cid:04d}",
            "n_features": len(members),
            "mz_med": round(members["mz"].median(), 4),
            "mz_min": round(members["mz"].min(), 4),
            "mz_max": round(members["mz"].max(), 4),
            "rt_med": round(members["rt"].median(), 2),
            "rt_min": round(members["rt"].min(), 2),
            "rt_max": round(members["rt"].max(), 2),
            "main_peak_mz": round(main_mz, 4),
            "main_peak_rt": round(main_rt, 2),
            "member_ids": ";".join(members["feature_id"].tolist()),
        })

    if compound_specs:
        spec_df = pd.DataFrame(compound_specs)
        spec_csv = os.path.join(output_dir, "ramclust_compound_spectra.csv")
        spec_df.to_csv(spec_csv, index=False)
        print(f"      ✅ 化合物谱: {spec_csv}")

    # 化合物 × 样本强度矩阵（契约文件由 _ramclust_build_outputs 统一写出）
    comp_int_df = pd.DataFrame(
        compound_intensities,
        index=[f"C{cid:04d}" for cid in range(1, n_clusters + 1)],
        columns=[regular_samples[i] for i in range(n_samples)],
    )
    comp_int_df.index.name = "compound"

    # 聚类统计
    cluster_summary = []
    for cid in range(1, n_clusters + 1):
        members = cluster_df[cluster_df["cluster"] == cid]
        cluster_summary.append({
            "cluster": cid,
            "n_features": len(members),
            "mz_range": round(members["mz"].max() - members["mz"].min(), 4),
            "rt_range": round(members["rt"].max() - members["rt"].min(), 2),
            "n_main_peaks": members["is_main_peak"].sum(),
        })

    if cluster_summary:
        summary_df = pd.DataFrame(cluster_summary)
        summary_csv = os.path.join(output_dir, "ramclust_cluster_summary.csv")
        summary_df.to_csv(summary_csv, index=False)
        print(f"      ✅ 聚类统计: {summary_csv}")

    # 契约输出（聚类分配 / 化合物强度 / 聚类级过滤特征表 / 摘要），
    # 与 R 适配器共用 _ramclust_build_outputs
    _ramclust_build_outputs(
        output_dir=output_dir,
        input_dir=input_dir,
        cluster_df=cluster_df,
        compound_intensities=comp_int_df,
        n_features_input=n_features,
        kept_n=kept_n,
        n_clusters=n_clusters,
        n_unclustered=n_unclustered,
        n_regular=len(regular_samples),
        n_qc=len(qc_samples),
        n_blank=len(blank_samples),
        st=st,
        sr=sr,
        maxt=maxt,
        deep_split=deep_split,
        min_module_size=min_module_size,
        cor_method=cor_method,
        linkage_method=linkage_method,
        t_start=t_start,
        implementation="python-heuristic",
    )

    print(f"\n✅ [RAMClust] 特征聚类完成!")

    if n_clusters == 0:
        print(f"\n⚠️  警告: 未产生任何聚类。建议:")
        print(f"    - 降低 min_module_size (当前 {min_module_size}) → 尝试 1")
        print(f"    - 调整 deep_split (当前 {deep_split}) → 尝试 3-4")
        print(f"    - 增大 st (当前 {st}) → 尝试 10")
        print(f"    - 增大 maxt (当前 {maxt}) → 尝试 5-10")


# ═══════════════════════════════════════════════════════════════════════════════
# mzAnnotation — 高分辨质谱 m/z 推定注释
# ═══════════════════════════════════════════════════════════════════════════════
# 参考: mzAnnotation R package (aberHRML/jasenfinch)
#       "Tools for Putative Annotation of Electrospray Ionisation
#       High Resolution Mass Spectrometry Data"
#       https://aberhrml.github.io/mzAnnotation/
#       https://github.com/jasenfinch/mzAnnotation
#
# mzAnnotation 的核心算法:
#   1. 正向 m/z 计算 (calcMZ) — 根据中性分子质量 M、加合物、同位素、
#      化学转化，计算预测的 m/z
#      m/z = ((nmol * (M + transformation) + isotope) / |charge|) + Add
#   2. 反向分子质量计算 (calcM) — 根据观测 m/z、加合物、同位素、
#      转化，反推中性分子质量
#      M = (((m/z - Add) * |charge| - isotope) / nmol) - transformation
#   3. 批量 m/z 注释 — 对峰表中的每个观测 m/z，尝试所有已知的
#      加合物/同位素/转化组合，输出可能的分子质量假设
#   4. 多数据库匹配 — 将计算出的中性质量与 HMDB、LipidMaps、
#      ChEBI 等参考数据库进行匹配
#
# 工作流位置:
#   峰检测 → 峰对齐 → [mzAnnotation 注释] → 统计 → 鉴定
#
# 与 CAMERA 的区别:
#   mzAnnotation 不依赖 RT 共流出信息或假谱图概念，而是基于
#   精确质量的纯计算注释。适合高分辨质谱 (>30k 分辨率) 数据，
#   在质量精度达到 sub-ppm 级别时可以提供高置信度的注释。


# 扩展加合物规则表（包含转化产物和同位素）
# 加合物规则表 — 对齐官方 mzAnnotation::adduct_rules() 58 条（正 39 + 负 18 + M）。
# 键为归一化记法（官方 Name 为 [M+H]1+ 形式，此处统一为 [M+H]+，见
# _normalize_adduct_notation），值 (nmol, charge, massdiff) 即官方 (xM, Charge, Add)：
#   neutral_mass = ((m/z - Add) * Charge) / xM
# 官方 "M"（xM=1, Charge=1, Add=0）不纳入——镜像 R 路径按极性后缀过滤，不参与关系对。
_EXTENDED_ADDUCT_RULES = {
    # ===== 正离子（官方 adduct_rules() 前 39 条）=====
    "pos": {
        "[M+3Na]3+":           (1, 3, 22.98922127),
        "[M+H+2Na]3+":         (1, 3, 15.66190639),
        "[M+2H+Na]3+":         (1, 3, 8.334591512),
        "[M+3H]3+":            (1, 3, 1.007276632),
        "[2M+3H2O+2H]2+":      (2, 2, 28.02312366),
        "[M+3ACN+2H]2+":       (1, 2, 62.54710028),
        "[M+2ACN+2H]2+":       (1, 2, 42.03382573),
        "[M+2Na]2+":           (1, 2, 22.98922127),
        "[M+ACN+2H]2+":        (1, 2, 21.52055118),
        "[M+H+K]2+":           (1, 2, 19.98521758),
        "[M+H+Na]2+":          (1, 2, 11.99824895),
        "[M+H+NH4]2+":         (1, 2, 9.520551183),
        "[M+2H]2+":            (1, 2, 1.007276632),
        "[M+2H-H2O-NH3]2+":    (1, 2, -16.51128026),
        "[2M+ACN+Na]+":        (2, 1, 64.01577037),
        "[2M+ACN+H]+":         (2, 1, 42.03382573),
        "[2M+K]+":             (2, 1, 38.96315853),
        "[2M+K41]+":           (2, 1, 40.9618259),
        "[2M+Na]+":            (2, 1, 22.98922127),
        "[2M+NH4]+":           (2, 1, 18.03382573),
        "[2M+H]+":             (2, 1, 1.007276632),
        "[M+IsoProp+Na+H]+":   (1, 1, 84.05456118),
        "[M+2ACN+H]+":         (1, 1, 83.06037484),
        "[M+DMSO+H]+":         (1, 1, 79.02121214),
        "[M+2K-H]+":           (1, 1, 76.91904043),
        "[M+ACN+Na]+":         (1, 1, 64.01577037),
        "[M+IsoProp+H]+":      (1, 1, 61.06479151),
        "[M+2Na-H]+":          (1, 1, 44.97116591),
        "[M+ACN+H]+":          (1, 1, 42.03382573),
        "[M+K]+":              (1, 1, 38.96315853),
        "[M+K41]+":            (1, 1, 40.9618259),
        "[M+H+CH3OH]+":        (1, 1, 33.03349138),
        "[M+Na]+":             (1, 1, 22.98922127),
        "[M+NH4]+":            (1, 1, 18.03382573),
        "[M+H]+":              (1, 1, 1.007276632),
        "[M1+.]+":             (1, 1, -0.0005484),
        "[M+H-NH3]+":          (1, 1, -16.01927247),
        "[M+H-H2O]+":          (1, 1, -17.00328805),
        "[M+H-FA]+":           (1, 1, -44.99820268),
    },
    # ===== 负离子（官方 adduct_rules() 后 18 条）=====
    "neg": {
        "[3M-H]-":             (3, 1, -1.007276632),
        "[2M+Hac-H]-":         (2, 1, 59.01385274),
        "[2M+FA-H]-":          (2, 1, 44.99820268),
        "[2M+Na-2H]-":         (2, 1, 20.97466801),
        "[2M-H]-":             (2, 1, -1.007276632),
        "[M+TFA-H]-":          (1, 1, 112.9855873),
        "[M+Br]-":             (1, 1, 78.91888602),
        "[M+Hac-H]-":          (1, 1, 59.01385274),
        "[M+FA-H]-":           (1, 1, 44.99820268),
        "[M+K-2H]-":           (1, 1, 36.94860527),
        "[M+K41-2H]-":         (1, 1, 38.94672527),
        "[M+Cl]-":             (1, 1, 34.96940111),
        "[M+Cl37]-":           (1, 1, 36.965896),
        "[M+Na-2H]-":          (1, 1, 20.97466801),
        "[M1-.]-":             (1, 1, 0.0005484),
        "[M-H]-":              (1, 1, -1.007276632),
        "[M-2H]2-":            (1, 2, -1.007276632),
        "[M-3H]3-":            (1, 3, -1.007276632),
    },
}

# 同位素质量差
_ISOTOPE_DIFFS = {
    "[13C]":     1.003355,
    "[13C2]":    2.006710,
    "[15N]":     0.997035,
    "[18O]":     2.004246,
    "[2H]":      1.006277,
    "[34S]":     1.995796,
    "[37Cl]":    1.997050,
    "[81Br]":    1.997954,
    "[13C][15N]":2.000390,
}

# 常见化学转化
_CHEMICAL_TRANSFORMATIONS = {
    "methylation":       14.015650,
    "demethylation":     -14.015650,
    "acetylation":       42.010565,
    "deacetylation":     -42.010565,
    "oxidation":         15.994915,
    "reduction":         -15.994915,
    "dihydroxylation":   31.989830,
    "hydration":         18.010565,
    "dehydration":       -18.010565,
    "glucuronidation":   176.032088,
    "sulfation":         79.956815,
    "glutathionylation": 305.068156,
    "phosphorylation":   79.966331,
    "glycosylation":     162.052824,
    "deglycosylation":   -162.052824,
    "decarboxylation":   -43.989829,
    "hydroxylation":     15.994915,
    "dehydroxylation":   -15.994915,
    "hydrogenation":     2.015650,
    "dehydrogenation":   -2.015650,
}


def calc_mz(
    M: float,
    adduct: str = "[M+H]+",
    isotope: Optional[str] = None,
    transformation: Optional[str] = None,
    polarity: str = "positive",
) -> float:
    """
    根据中性分子质量 M 计算观测 m/z。

    正向计算: 已知分子质量 → 预测质谱图中的 m/z

    公式:
        m/z = ((nmol * (M + transformation) + isotope) / |charge|) + Add

    参考: mzAnnotation::calcMZ()

    Parameters
    ----------
    M : float
        中性分子的单同位素质量 (Da)。
    adduct : str, default="[M+H]+"
        加合物类型。必须是 _EXTENDED_ADDUCT_RULES 中的键。
    isotope : str, optional
        同位素类型，如 "[13C]"。
    transformation : str, optional
        化学转化类型，如 "methylation"。
    polarity : str, default="positive"
        电离模式。

    Returns
    -------
    float
        预测的 m/z 值。
    """
    pol = "pos" if polarity == "positive" else "neg"
    rules = _EXTENDED_ADDUCT_RULES.get(pol, {})

    if adduct not in rules:
        raise ValueError(f"未知加合物 '{adduct}'。可用的正离子加合物: "
                         f"{list(rules.keys())[:10]}...")

    nmol, charge, massdiff_adduct = rules[adduct]

    # 同位素贡献
    massdiff_isotope = _ISOTOPE_DIFFS.get(isotope, 0.0) if isotope else 0.0

    # 化学转化贡献
    massdiff_trans = _CHEMICAL_TRANSFORMATIONS.get(transformation, 0.0) if transformation else 0.0

    mz = (
        (nmol * (M + massdiff_trans) + massdiff_isotope) / abs(charge)
        + massdiff_adduct
    )

    return mz


def calc_molecular_mass(
    mz: float,
    adduct: str = "[M+H]+",
    isotope: Optional[str] = None,
    transformation: Optional[str] = None,
    polarity: str = "positive",
) -> float:
    """
    根据观测 m/z 反推中性分子质量。

    反向计算: 已知质谱图中的 m/z → 推测分子质量

    公式:
        M = (((m/z - Add) * |charge| - isotope) / nmol) - transformation

    参考: mzAnnotation::calcM()

    Parameters
    ----------
    mz : float
        观测到的 m/z 值。
    adduct : str, default="[M+H]+"
        加合物类型。
    isotope : str, optional
        同位素类型。
    transformation : str, optional
        化学转化类型。
    polarity : str, default="positive"
        电离模式。

    Returns
    -------
    float
        推测的中性分子质量 (Da)。
    """
    pol = "pos" if polarity == "positive" else "neg"
    rules = _EXTENDED_ADDUCT_RULES.get(pol, {})

    if adduct not in rules:
        raise ValueError(f"未知加合物 '{adduct}'。")

    nmol, charge, massdiff_adduct = rules[adduct]

    massdiff_isotope = _ISOTOPE_DIFFS.get(isotope, 0.0) if isotope else 0.0
    massdiff_trans = _CHEMICAL_TRANSFORMATIONS.get(transformation, 0.0) if transformation else 0.0

    M = (
        ((mz - massdiff_adduct) * abs(charge) - massdiff_isotope) / nmol
        - massdiff_trans
    )

    return M


# 官方 mzAnnotation::relationshipCalculator 全对自连接扩展性上限：
#   候选离子表 Ms = 特征 × adduct（正 39 / 负 18），包内部 expand_grid(ID1=Ms$ID, ID2=Ms$ID)
#   需分配 C² 个元素（C = 候选数）。R 向量长度上限 2^31-1 → C 最大 46340。
#   实测真实数据（每样本 1212 特征 × 39 正 adduct = 47268 候选）即超限崩溃，故留安全余量。
_MZANN_R_MAX_CANDIDATES = 45000
# mzAnnotation 本身只判断精确质量关系；用于“冗余过滤”时，还必须要求两个
# 色谱特征共洗脱。当前公共接口没有 RT 容差参数，沿用本步骤统一的秒单位，
# 采用保守的 5 秒内部窗口，避免全色谱范围内的理论关系直接触发删除。
_MZANN_REDUNDANCY_RT_TOLERANCE_SECONDS = 5.0


def _mzannotation_r_over_limit(
    input_dir: str,
    file_pattern: str,
    polarity: str,
    max_features: int,
) -> Tuple[bool, str]:
    """判断 mzAnnotation R 路径是否因全对自连接候选数超限而无法运行。

    返回 (是否超限, 说明消息)。仅供调度器在 engine="auto" 时回退 Python、
    engine="r" 时报清晰错误使用。不改变正常错误处理：加载失败返回 (False, "")，
    让真实实现抛权威异常。
    """
    adduct_n = 39 if polarity == "positive" else 18
    try:
        peak_tables = _load_peak_tables_from_dir(input_dir, file_pattern)
    except Exception:
        return False, ""
    for sample_name, df in peak_tables.items():
        n = min(len(df), max_features) if max_features else len(df)
        candidates = n * adduct_n
        if candidates > _MZANN_R_MAX_CANDIDATES:
            return True, (
                f"样本 {sample_name} 特征数 {n} × {adduct_n} 个 adduct = {candidates} 候选，"
                f"超过官方 relationshipCalculator 全对自连接上限 "
                f"(> {_MZANN_R_MAX_CANDIDATES} 候选，R long-vector 2^31-1 元素)"
            )
    return False, ""


# mzAnnotation
def redundant_feature_filtering_mzannotation_impl(
    input_dir: str,
    output_dir: str,
    file_pattern: str = "*.csv",
    polarity: str = "positive",
    ppm: float = 5.0,
    mzabs: float = 0.001,
    max_annotations_per_feature: int = 5,
    include_isotopes: bool = True,
    include_transformations: bool = True,
    filter_redundant_adducts: bool = True,
    mass_range: Optional[Tuple[float, float]] = None,
    charge_range: Tuple[int, int] = (1, 3),
    min_oidscore: float = 0.3,
    max_features: int = 15000,
    engine: str = "auto",
):
    """
    冗余特征过滤 — mzAnnotation 调度器。

    根据 engine 选择执行引擎:
      - "r"      : 调用 R 版 mzAnnotation（_mzannotation_r_impl：单样本峰表 m/z 向量
                   → relationshipCalculator 官方关系对 → 公共 _mzannotation_build_outputs）
      - "python" : 调用 Python 回退实现
      - "auto"   : 优先 R，R 包不可用或候选数超限（_mzannotation_r_over_limit，
                   官方 relationshipCalculator 全对自连接超出 R long-vector 上限）时
                   回退 Python 回退实现

    Parameters
    ----------
    engine : str, default="auto"
        执行引擎: "auto" | "r" | "python"。
    """
    eng = _resolve_engine("mzAnnotation", engine)
    # 归一化电离模式（见 _normalize_polarity）。mzAnnotation 的 R 脚本与 Python
    # 回退都以 `polarity == "positive"` 决定取正/负加合物集，非规范值会静默走负离子。
    polarity = _normalize_polarity(polarity)
    _validate_step3_params("mzAnnotation", {
        "polarity": polarity,
        "ppm": ppm,
        "mzabs": mzabs,
        "max_annotations_per_feature": max_annotations_per_feature,
        "include_isotopes": include_isotopes,
        "min_oidscore": min_oidscore,
        "charge_range": charge_range,
    })

    # —— 尺寸守卫：官方 relationshipCalculator 是全对自连接（候选数 = 特征×adduct，
    #    C² > 2^31-1 时 R 崩）。仅当解析到 R 路径时检查：engine="r"（显式）→ 报清晰错误；
    #    engine="auto" → 回退 Python 回退实现；engine="python" 不经过此分支。
    if eng == "r":
        over_limit, guard_msg = _mzannotation_r_over_limit(
            input_dir, file_pattern, polarity, max_features
        )
        if over_limit:
            if engine == "r":
                raise RuntimeError(
                    f"[mzAnnotation] R 路径无法处理当前数据规模：{guard_msg}。"
                    f"请改用 engine='python' 或 engine='auto'（自动回退 Python）。"
                )
            print(f"[mzAnnotation] ⚠️ {guard_msg}，engine=auto 回退 Python 回退实现")
            eng = "python"

    if eng == "r":
        return _mzannotation_r_impl(
            input_dir=input_dir,
            output_dir=output_dir,
            file_pattern=file_pattern,
            polarity=polarity,
            ppm=ppm,
            mzabs=mzabs,
            max_annotations_per_feature=max_annotations_per_feature,
            include_isotopes=include_isotopes,
            include_transformations=include_transformations,
            filter_redundant_adducts=filter_redundant_adducts,
            mass_range=mass_range,
            charge_range=charge_range,
            min_oidscore=min_oidscore,
            max_features=max_features,
        )
    return _mzannotation_python_impl(
        input_dir=input_dir,
        output_dir=output_dir,
        file_pattern=file_pattern,
        polarity=polarity,
        ppm=ppm,
        mzabs=mzabs,
        max_annotations_per_feature=max_annotations_per_feature,
        include_isotopes=include_isotopes,
        include_transformations=include_transformations,
        filter_redundant_adducts=filter_redundant_adducts,
        mass_range=mass_range,
        charge_range=charge_range,
        min_oidscore=min_oidscore,
        max_features=max_features,
    )


def _mzannotation_build_outputs(
    output_dir: str,
    input_dir: str,
    annotated_frames: List[Tuple[str, pd.DataFrame]],
    sample_stats: Dict[str, dict],
    polarity: str,
    ppm: float,
    mzabs: float,
    max_annotations_per_feature: int,
    include_isotopes: bool,
    include_transformations: bool,
    n_adduct_rules: int,
    t_start: float,
    relationship_frames: Optional[List[pd.DataFrame]] = None,
) -> None:
    """由逐样本注释帧生成 mzAnnotation 契约输出文件（Python 回退与 R 适配器共用）：
      - {sample}_mzannotation_annotated.csv   逐样本带注释峰表
      - {sample}_mzannotation_redundant.csv   逐样本冗余特征列表（非空时）
      - all_mzannotation_annotated.csv        合并注释峰表
      - {sample}_mzannotation_relationships.csv / all_mzannotation_relationships.csv
        官方 relationshipCalculator 关系对字段 + 项目追溯键
      - mzannotation_summary.txt              统计摘要

    契约文件名与列结构保持与抽取前完全一致，保证下游消费方不受影响。
    注：{sample}_mzannotation_hypotheses.csv（注释假设明细）为 Python 回退的辅助
    文件，R 适配器不产出（R 路径只有官方 relationshipCalculator 关系对，无逐特征
    假设表）。
    """
    # 逐样本带注释峰表 + 冗余特征列表
    for index, (sample_name, df_out) in enumerate(annotated_frames):
        df_out = df_out.copy()
        df_out["sample"] = sample_name
        annotated_frames[index] = (sample_name, df_out)
        # 记法归一化兜底：best_adduct 统一为 [M+H]+ 记法（R 路径 official 输出可能带
        # [M+H]1+，Python 回退已用归一化键名；此处幂等，确保契约 CSV 无 "1+" 残留）
        if "best_adduct" in df_out.columns:
            df_out["best_adduct"] = df_out["best_adduct"].map(_normalize_adduct_notation)
        annotated_csv = os.path.join(output_dir, f"{sample_name}_mzannotation_annotated.csv")
        df_out.to_csv(annotated_csv, index=False)
        print(f"      ✅ {annotated_csv}")
        redundant_df = df_out[df_out["is_redundant"]].copy()
        if len(redundant_df) > 0:
            redundant_csv = os.path.join(output_dir, f"{sample_name}_mzannotation_redundant.csv")
            redundant_df.to_csv(redundant_csv, index=False)
            print(f"      ✅ {redundant_csv} ({len(redundant_df)} 个冗余特征)")

    # 合并注释峰表
    if annotated_frames:
        merged_df = pd.concat([f for _, f in annotated_frames], ignore_index=True)
        merged_csv = os.path.join(output_dir, "all_mzannotation_annotated.csv")
        merged_df.to_csv(merged_csv, index=False)
        print(f"\n  ✅ 合并注释峰表: {merged_csv} ({len(merged_df)} 个特征)")

    input_table = os.path.join(input_dir, "feature_table.csv")
    if annotated_frames and os.path.isfile(input_table):
        original, sample_columns = normalize_feature_table(read_table(input_table), require_samples=False)
        if sample_columns:
            votes = merged_df.groupby("feature_id")["is_redundant"].mean()
            redundant_ids = set(votes[votes >= 0.5].index)
            original[~original["feature_id"].isin(redundant_ids)].to_csv(
                os.path.join(output_dir, "feature_table_filtered.csv"), index=False,
            )

    relationship_columns = [
        "sample", "feature_id1", "feature_id2", "m/z1", "m/z2",
        "Adduct1", "Adduct2", "Isotope1", "Isotope2",
        "Transformation1", "Transformation2", "Error", "Error_ppm",
    ]
    relationship_frames = relationship_frames or []
    normalized_relationships = []
    for frame in relationship_frames:
        normalized = frame.reindex(columns=relationship_columns)
        sample_name = str(normalized["sample"].iloc[0]) if len(normalized) else str(
            frame.attrs.get("sample", "sample")
        )
        sample_csv = os.path.join(
            output_dir, f"{sample_name}_mzannotation_relationships.csv"
        )
        normalized.to_csv(sample_csv, index=False)
        normalized_relationships.append(normalized)
        print(f"      ✅ 关系对: {sample_csv} ({len(normalized)} 对)")
    all_relationships = (
        pd.concat(normalized_relationships, ignore_index=True)
        if normalized_relationships else pd.DataFrame(columns=relationship_columns)
    )
    all_relationships.to_csv(
        os.path.join(output_dir, "all_mzannotation_relationships.csv"), index=False
    )

    # 摘要
    t_elapsed = time.time() - t_start
    total_features = sum(s["total_features"] for s in sample_stats.values())
    total_redundant = sum(s["redundant_features"] for s in sample_stats.values())
    total_pairs = sum(s["feature_pairs"] for s in sample_stats.values())

    summary_lines = [
        "=" * 60,
        "  mzAnnotation High-Resolution m/z Annotation — 统计摘要",
        "=" * 60,
        f"  输入目录: {input_dir}",
        f"  样本数: {len(sample_stats)}",
        f"  总特征数: {total_features}",
        f"  注释特征数: {sum(s['annotated_features'] for s in sample_stats.values())}",
        f"  特征关联对数: {total_pairs}",
        f"  冗余特征数: {total_redundant} ({100*total_redundant/max(total_features,1):.1f}%)",
        f"  非冗余特征数: {total_features - total_redundant}",
        f"  电离模式: {polarity}",
        f"  加合物规则数: {n_adduct_rules}",
        f"  参数: ppm={ppm}, mzabs={mzabs}, max_annotations={max_annotations_per_feature}",
        f"       include_isotopes={include_isotopes}, "
        f"include_transformations={include_transformations}",
        f"  运行时间: {t_elapsed:.1f} 秒",
        "",
    ]
    for sample, stats in sample_stats.items():
        summary_lines.append(
            f"  {sample}: {stats['total_features']}个特征 → "
            f"{stats['redundant_features']}个冗余, "
            f"{stats['feature_pairs']}对关联"
        )
    summary_lines.append("=" * 60)

    summary_out = os.path.join(output_dir, "mzannotation_summary.txt")
    with open(summary_out, "w", encoding="utf-8") as f:
        f.write("\n".join(summary_lines))
    for line in summary_lines:
        print(line)


def _mzannotation_r_script(
    polarity: str,
    limit: float,
) -> str:
    """生成 mzAnnotation relationshipCalculator R 脚本（仿 src/tools/XCMS.py 的
    f-string 风格）。

    脚本读单样本峰表 CSV（feature_id/mz/rt/intensity），按极性取官方 adduct 集
    （adduct_names() 按 Name 后缀过滤：正离子 "+$" 39 条 / 负离子 "-$" 18 条），
    调官方 relationshipCalculator()，write.csv 产出两份 raw 表：
      - 关系对（m/z1/m/z2/Adduct1/Adduct2/Isotope1/Isotope2/Transformation1/
        Transformation2/Error，统一 9 列 schema：0 行时 R 输出带 ID1/ID2 前缀 11 列，
        ≥1 行时无 ID 前缀 9 列，脚本统一裁剪为 9 列）
      - adduct_rules() 表（Name/Charge/xM/Add，供 Python 端算 neutral_mass）

    参照 T0.5 探针结论（mzAnnotation 2.0.0）:
    - calcMZ 第一个参数是中性质量 M 而非 mz；adduct 必须显式传（adducts=NULL 报错
      object 'Adduct' not found，不传默认仅负离子 3 条）。
    - relationshipCalculator 输出 schema 随行数变化：0 行 11 列 / ≥1 行 9 列。
    - 不传 isotopes/transformations：T1.6 实测传 isotope_names() 会按 8 种同位素 ×
      全部加合物交叉生成 ~features²×isotopes² 量级的噪声关系对（3 特征出 190 行，
      且出现 [M+3H]3+ vs [M+3Na]3+ 这类跨加合物错误配对），语义不可靠且组合爆炸，
      故 R 路径仅产出官方 adduct 关系对（见 _mzannotation_r_impl docstring）。
    """
    return f'''{_r_libpaths_prefix()}
suppressMessages(library(mzAnnotation))
options(warn = -1)

args <- commandArgs(trailingOnly = TRUE)
peaktab_csv <- args[1]
out_rc_csv <- args[2]
out_adduct_rules_csv <- args[3]
limit <- as.numeric(args[4])
polarity <- args[5]

tab <- read.csv(peaktab_csv, stringsAsFactors = FALSE, check.names = FALSE)
mz <- as.numeric(tab$mz)

# 按极性取官方 adduct 集（adduct_rules() 58 条，正负同表，Charge 为绝对值，
# 正负由 Name 后缀 +/- 区分；T0.5 探针确认正离子 39 条 "+$" / 负离子 18 条 "-$"）
all_adducts <- mzAnnotation::adduct_names()
if (polarity == "positive") {{
  adducts <- all_adducts[grepl("\\\\+$", all_adducts)]
}} else {{
  adducts <- all_adducts[grepl("-$", all_adducts)]
}}

rc <- mzAnnotation::relationshipCalculator(
  mz = mz,
  limit = limit,
  adducts = adducts
)

# 统一 schema：0 行时 R 输出带 ID1/ID2 前缀（11 列），≥1 行时无（9 列）
rc <- rc[, c("m/z1", "m/z2", "Adduct1", "Adduct2", "Isotope1", "Isotope2",
             "Transformation1", "Transformation2", "Error"), drop = FALSE]
write.csv(rc, out_rc_csv, row.names = FALSE)
cat(sprintf("relationships %d -> %s\\n", nrow(rc), out_rc_csv))

ar <- mzAnnotation::adduct_rules()
write.csv(ar, out_adduct_rules_csv, row.names = FALSE)
cat(sprintf("adduct_rules %d x %d -> %s\\n", nrow(ar), ncol(ar), out_adduct_rules_csv))
'''


def _mzannotation_r_impl(
    input_dir: str,
    output_dir: str,
    file_pattern: str = "*.csv",
    polarity: str = "positive",
    ppm: float = 5.0,
    mzabs: float = 0.001,
    max_annotations_per_feature: int = 5,
    include_isotopes: bool = True,
    include_transformations: bool = True,
    filter_redundant_adducts: bool = True,
    mass_range: Optional[Tuple[float, float]] = None,
    charge_range: Tuple[int, int] = (1, 3),
    min_oidscore: float = 0.3,
    max_features: int = 15000,
):
    """
    mzAnnotation R 适配器（engine="r"）。

    对每个样本：把单样本峰表（feature_id/mz/rt/intensity）传给
    _mzannotation_r_script 生成的 R 脚本，调官方 relationshipCalculator() 产出
    m/z 关系对（同一中性分子的不同加合物形式），write.csv 产出 raw 表，经
    _run_rscript 执行后解析回 Python：m/z → feature_id 最近匹配（容差内，参照
    _camera_nearest_feature），再与 Python 回退共用 _mzannotation_build_outputs
    生成契约输出（逐样本 annotated/redundant + 合并表 + 摘要）。

    注意（与 Python 回退的差异，均为记录性差异，不改变契约文件结构）:
    - 关系来源：R 路径关系对直接来自官方 relationshipCalculator（同一中性 M 的
      加合物配对）；Python 回退用 adduct 规则表按中性质量桶自建特征对。
    - include_isotopes/include_transformations 在 R 路径不参与 relationshipCalculator
      （传 isotope_names() 会产出跨加合物噪声关系对且组合爆炸，T1.6 探针实测
      3 特征出 190 行），因此 R 路径不产出 isotope/transformation 关系，无需映射
      到契约的 isotope_group/neutral_loss 语义；isotope/transformation 的逐特征
      展开仅 Python 回退提供。
    - 冗余规则（R 路径，与 Python 回退语义对齐）：
        1) 关系对规则：每对官方关系中，非准分子离子成员且强度 < 对方 0.8× → 冗余
        2) 源内产物规则：best_adduct 为源内产物（[2M/[3M 二聚体或含 H-H2O/
           H-NH3/H-FA 中性丢失）且 filter_redundant_adducts=True → 冗余
        准分子离子判定沿用 Python 回退的宽匹配：adduct 名含 "[M+H]"/"[M-H]"/
        "[M+Na]"/"[M+NH4]"。
    - R 先用全表最大容差生成候选关系，解析时再按每对中性质量应用
      ppm/mzabs、mass_range、charge_range 和 min_oidscore，并按
      max_annotations_per_feature 截断，避免高质量峰放宽低质量关系的容差。
    """
    print(f"\n[mzAnnotation/R] 开始高分辨质谱 m/z 推定注释（R 引擎）...")
    print(f"  输入目录: {input_dir}")
    print(f"  电离模式: {polarity}")
    print(f"  参数: ppm={ppm}, mzabs={mzabs}, max_annotations={max_annotations_per_feature}")
    print(f"      include_isotopes={include_isotopes}, "
          f"include_transformations={include_transformations}")

    t_start = time.time()

    if not os.path.isdir(input_dir):
        raise FileNotFoundError(f"输入目录不存在: {input_dir}")
    os.makedirs(output_dir, exist_ok=True)

    peak_tables = _load_peak_tables_from_dir(input_dir, file_pattern)
    print(f"  加载 {len(peak_tables)} 个峰表")

    def _nearest_fid(mz_val: float, ft_mz: list, fid_list: list, tol: float):
        best_idx, best_dist = None, None
        for j, m_ref in enumerate(ft_mz):
            if m_ref is None or abs(mz_val - m_ref) > tol:
                continue
            if best_dist is None or abs(mz_val - m_ref) < best_dist:
                best_dist = abs(mz_val - m_ref)
                best_idx = j
        return fid_list[best_idx] if best_idx is not None else None

    annotated_frames = []
    relationship_frames = []
    sample_stats = {}
    r_adduct_rules: Dict[str, Tuple[int, int, float]] = {}

    for sample_name, df in peak_tables.items():
        print(f"\n  --- 处理样本: {sample_name} ({len(df)} 个特征) ---")

        # —— 特征数过多时按强度取 top-N（与 Python 回退一致）——
        if len(df) > max_features:
            print(f"      ⚠️ 特征数 {len(df)} 超过 max_features={max_features}，按强度取 top-{max_features}")
            if "intensity" in df.columns:
                df = df.nlargest(max_features, "intensity")
            else:
                df = df.iloc[:max_features]
            df = df.reset_index(drop=True)
            print(f"      缩减至 {len(df)} 个特征")

        mz_array = pd.to_numeric(df["mz"], errors="coerce").to_numpy(dtype=float)
        if "rt" in df.columns:
            rt_array = pd.to_numeric(df["rt"], errors="coerce").fillna(np.inf).to_numpy(dtype=float)
        else:
            rt_array = np.zeros(len(df), dtype=float)
        if "intensity" in df.columns:
            int_array = pd.to_numeric(df["intensity"], errors="coerce").fillna(0.0).to_numpy(dtype=float)
        else:
            int_array = np.ones(len(df))
        n = len(df)

        # 单特征无法构成关系对 → 保持未注释（0 对关系）
        if n < 2:
            print(f"      ⚠️ 特征数 < 2，跳过 R 计算，特征保持未注释")
            df_out = df.copy()
            df_out["best_adduct"] = [""] * n
            df_out["neutral_mass"] = [np.nan] * n
            df_out["num_annotations"] = [0] * n
            df_out["is_redundant"] = [False] * n
            df_out["redundancy_reason"] = [""] * n
            annotated_frames.append((sample_name, df_out))
            sample_stats[sample_name] = {
                "total_features": n,
                "annotated_features": 0,
                "adduct_types": 0,
                "feature_pairs": 0,
                "redundant_features": 0,
                "non_redundant_features": n,
                "total_hypotheses": 0,
            }
            empty_relationships = pd.DataFrame()
            empty_relationships.attrs["sample"] = sample_name
            relationship_frames.append(empty_relationships)
            continue

        # ---- 运行 R relationshipCalculator ----
        # relationshipCalculator 比较的是中性质量 M，多电荷情况下 M
        # 可显著高于观测 m/z。候选生成 limit 必须覆盖所选规则可反推的
        # 最大 M，随后仍由逐关系容差做精确二次过滤。
        pol = "pos" if polarity == "positive" else "neg"
        max_observed_mz = float(mz_array.max())
        candidate_neutral_max = max_observed_mz
        for name, (xm, charge, add) in _EXTENDED_ADDUCT_RULES.get(pol, {}).items():
            if not (charge_range[0] <= abs(charge) <= charge_range[1]):
                continue
            if _mzannotation_oidscore(name) < min_oidscore:
                continue
            neutral = ((max_observed_mz - add) * abs(charge)) / xm
            if neutral > 0:
                candidate_neutral_max = max(candidate_neutral_max, neutral)
        if mass_range:
            candidate_neutral_max = min(candidate_neutral_max, mass_range[1])
        limit = max(mzabs, candidate_neutral_max * ppm / 1e6)
        raw_csv = os.path.join(output_dir, "_mzannotation_raw.csv")
        adduct_rules_csv = os.path.join(output_dir, "_mzannotation_adduct_rules_raw.csv")
        tmpdir = tempfile.mkdtemp(prefix="mzannotation_r_input_")
        try:
            peaktab_csv = os.path.join(tmpdir, "mzannotation_peaktab.csv")
            df[["feature_id", "mz", "rt", "intensity"]].to_csv(peaktab_csv, index=False)
            r_script = _mzannotation_r_script(polarity=polarity, limit=limit)
            _run_rscript(r_script, peaktab_csv, raw_csv, adduct_rules_csv,
                         f"{limit:.9f}", polarity)
        finally:
            shutil.rmtree(tmpdir, ignore_errors=True)

        if not os.path.isfile(raw_csv):
            raise RuntimeError(f"[mzAnnotation/R] R 脚本未产出 {raw_csv}")

        # ---- 解析关系对（兼容 0 行 11 列 / ≥1 行 9 列 schema）----
        raw = pd.read_csv(raw_csv)
        raw = raw.rename(columns={"m/z1": "mz1", "m/z2": "mz2"})
        for dropcol in ("ID1", "ID2"):
            if dropcol in raw.columns:
                raw = raw.drop(columns=[dropcol])
        if len(raw) == 0 or "mz1" not in raw.columns or "mz2" not in raw.columns:
            print(f"      无关系对（R 输出 0 行），特征保持未注释")
            df_out = df.copy()
            df_out["best_adduct"] = [""] * n
            df_out["neutral_mass"] = [np.nan] * n
            df_out["num_annotations"] = [0] * n
            df_out["is_redundant"] = [False] * n
            df_out["redundancy_reason"] = [""] * n
            annotated_frames.append((sample_name, df_out))
            sample_stats[sample_name] = {
                "total_features": n,
                "annotated_features": 0,
                "adduct_types": 0,
                "feature_pairs": 0,
                "redundant_features": 0,
                "non_redundant_features": n,
                "total_hypotheses": 0,
            }
            empty_relationships = pd.DataFrame()
            empty_relationships.attrs["sample"] = sample_name
            relationship_frames.append(empty_relationships)
            continue

        # adduct_rules（首个样本解析一次，58 条正负同表，供 neutral_mass 计算）
        if not r_adduct_rules and os.path.isfile(adduct_rules_csv):
            ar = pd.read_csv(adduct_rules_csv)
            for _, r in ar.iterrows():
                add = float(r["Add"]) if not pd.isna(r["Add"]) else 0.0
                r_adduct_rules[str(r["Name"])] = (int(r["Charge"]), int(r["xM"]), add)
        if not r_adduct_rules:
            print("  ⚠️ adduct_rules 未解析，neutral_mass 将不可用")

        mz1 = pd.to_numeric(raw["mz1"], errors="coerce").to_numpy(dtype=float)
        mz2 = pd.to_numeric(raw["mz2"], errors="coerce").to_numpy(dtype=float)
        adduct1 = raw["Adduct1"].fillna("").astype(str).tolist()
        adduct2 = raw["Adduct2"].fillna("").astype(str).tolist()
        isotope1 = raw.get("Isotope1", pd.Series([np.nan] * len(raw))).tolist()
        isotope2 = raw.get("Isotope2", pd.Series([np.nan] * len(raw))).tolist()
        transformation1 = raw.get(
            "Transformation1", pd.Series([np.nan] * len(raw))
        ).tolist()
        transformation2 = raw.get(
            "Transformation2", pd.Series([np.nan] * len(raw))
        ).tolist()
        ft_mz = mz_array.tolist()
        fid_list = df["feature_id"].astype(str).tolist()
        pos_of_fid = {fid: i for i, fid in enumerate(fid_list)}
        adducts_by_idx: List[List[Tuple[str, float]]] = [[] for _ in range(n)]
        feature_is_redundant = [False] * n
        pair_nonquasi_reasons = set()
        pair_ips_reasons = set()
        relationship_rows = []
        n_pairs = 0
        for i in range(len(raw)):
            a, b = mz1[i], mz2[i]
            if np.isnan(a) or np.isnan(b):
                continue
            aa, ab = adduct1[i], adduct2[i]
            rule_a = r_adduct_rules.get(aa)
            rule_b = r_adduct_rules.get(ab)
            if rule_a is None or rule_b is None:
                continue
            charge_a, xm_a, add_a = rule_a
            charge_b, xm_b, add_b = rule_b
            if not (charge_range[0] <= abs(charge_a) <= charge_range[1]):
                continue
            if not (charge_range[0] <= abs(charge_b) <= charge_range[1]):
                continue
            if _mzannotation_oidscore(aa) < min_oidscore:
                continue
            if _mzannotation_oidscore(ab) < min_oidscore:
                continue
            neutral_a = ((a - add_a) * abs(charge_a)) / xm_a
            neutral_b = ((b - add_b) * abs(charge_b)) / xm_b
            if neutral_a <= 0 or neutral_b <= 0:
                continue
            if mass_range and not (
                mass_range[0] <= neutral_a <= mass_range[1]
                and mass_range[0] <= neutral_b <= mass_range[1]
            ):
                continue
            pair_tol = max(mzabs, ppm * max(neutral_a, neutral_b) / 1e6)
            relationship_error = abs(neutral_a - neutral_b)
            if relationship_error > pair_tol:
                continue

            fid_a = _nearest_fid(a, ft_mz, fid_list, max(mzabs, ppm * a / 1e6, 1e-6))
            fid_b = _nearest_fid(b, ft_mz, fid_list, max(mzabs, ppm * b / 1e6, 1e-6))
            if fid_a is None or fid_b is None or fid_a == fid_b:
                continue
            ia, ib = pos_of_fid[fid_a], pos_of_fid[fid_b]
            if aa:
                adducts_by_idx[ia].append((aa, relationship_error))
            if ab:
                adducts_by_idx[ib].append((ab, relationship_error))
            n_pairs += 1
            mean_neutral = (neutral_a + neutral_b) / 2
            relationship_rows.append({
                "sample": sample_name,
                "feature_id1": fid_a,
                "feature_id2": fid_b,
                "m/z1": a,
                "m/z2": b,
                "Adduct1": aa,
                "Adduct2": ab,
                "Isotope1": isotope1[i],
                "Isotope2": isotope2[i],
                "Transformation1": transformation1[i],
                "Transformation2": transformation2[i],
                "Error": relationship_error,
                "Error_ppm": relationship_error / mean_neutral * 1e6,
            })
            if abs(rt_array[ia] - rt_array[ib]) > _MZANN_REDUNDANCY_RT_TOLERANCE_SECONDS:
                continue
            # 关系对规则：非准分子离子成员且明显更弱 → 冗余（对齐 Python 回退）
            if aa and not _is_quasi_adduct(aa) and int_array[ia] < int_array[ib] * 0.8:
                feature_is_redundant[ia] = True
                pair_nonquasi_reasons.add(ia)
            if ab and not _is_quasi_adduct(ab) and int_array[ib] < int_array[ia] * 0.8:
                feature_is_redundant[ib] = True
                pair_nonquasi_reasons.add(ib)
            if filter_redundant_adducts:
                if aa and _is_ips_neutral_loss_adduct(aa):
                    feature_is_redundant[ia] = True
                    pair_ips_reasons.add(ia)
                if ab and _is_ips_neutral_loss_adduct(ab):
                    feature_is_redundant[ib] = True
                    pair_ips_reasons.add(ib)

        # ---- 每特征最佳注释 / neutral_mass / num_annotations ----
        feature_adduct_label = [""] * n
        feature_neutral_mass = [np.nan] * n
        feature_num_annotations = [0] * n
        for idx in range(n):
            best_error_by_adduct = {}
            for adduct, relationship_error in adducts_by_idx[idx]:
                best_error_by_adduct[adduct] = min(
                    relationship_error,
                    best_error_by_adduct.get(adduct, float("inf")),
                )
            ads = sorted(
                best_error_by_adduct.items(),
                key=lambda x: (
                    not _is_quasi_adduct(x[0]),
                    x[1],
                    -_mzannotation_oidscore(x[0]),
                ),
            )[:max_annotations_per_feature]
            feature_num_annotations[idx] = len(ads)
            if ads:
                quasi_ads = [a for a, _ in ads if _is_quasi_adduct(a)]
                best = quasi_ads[0] if quasi_ads else min(ads, key=lambda x: x[1])[0]
                feature_adduct_label[idx] = best
                rule = r_adduct_rules.get(best)
                if rule and not np.isnan(mz_array[idx]):
                    charge, xm, add = rule
                    # mzAnnotation::calculateMs: M = ((mz - Add) * Charge) / xM
                    M = ((mz_array[idx] - add) * abs(charge)) / xm
                    if M > 0:
                        feature_neutral_mass[idx] = round(M, 4)
        # ---- 冗余原因（对齐 Python 回退的 redundancy_reason 语义）----
        redundancy_reason = [""] * n
        for idx in range(n):
            if feature_is_redundant[idx]:
                reasons = []
                if idx in pair_ips_reasons:
                    reasons.append("in_source_product")
                if idx in pair_nonquasi_reasons:
                    reasons.append("non_quasi_molecular_ion")
                redundancy_reason[idx] = ";".join(reasons) if reasons else "low_intensity_adduct"

        n_annotated = sum(1 for l in feature_adduct_label if l)
        n_redundant = sum(1 for x in feature_is_redundant if x)
        n_adduct_types = len(set(feature_adduct_label)) - (1 if "" in feature_adduct_label else 0)

        df_out = df.copy()
        # 记法归一化：官方 relationshipCalculator 输出 [M+H]1+，契约统一为 [M+H]+
        df_out["best_adduct"] = [_normalize_adduct_notation(x) for x in feature_adduct_label]
        df_out["neutral_mass"] = feature_neutral_mass
        df_out["num_annotations"] = feature_num_annotations
        df_out["is_redundant"] = feature_is_redundant
        df_out["redundancy_reason"] = redundancy_reason
        annotated_frames.append((sample_name, df_out))
        relationships_df = pd.DataFrame(relationship_rows)
        relationships_df.attrs["sample"] = sample_name
        relationship_frames.append(relationships_df)
        sample_stats[sample_name] = {
            "total_features": n,
            "annotated_features": n_annotated,
            "adduct_types": n_adduct_types,
            "feature_pairs": n_pairs,
            "redundant_features": n_redundant,
            "non_redundant_features": n - n_redundant,
            "total_hypotheses": n_pairs,  # R 路径：官方关系对数（Python 回退为假设数）
        }
        print(f"      统计: {n} 个特征 → {n_annotated} 个被注释, "
              f"{n_redundant} 个冗余 ({100*n_redundant/max(n,1):.1f}%), "
              f"{n_pairs} 对相关")

    # ---- 契约输出（与 Python 回退共用）----
    n_adduct_rules_used = len([
        name for name in r_adduct_rules
        if (name.endswith("+") if polarity == "positive" else name.endswith("-"))
    ])
    _mzannotation_build_outputs(
        output_dir=output_dir,
        input_dir=input_dir,
        annotated_frames=annotated_frames,
        sample_stats=sample_stats,
        polarity=polarity,
        ppm=ppm,
        mzabs=mzabs,
        max_annotations_per_feature=max_annotations_per_feature,
        include_isotopes=include_isotopes,
        include_transformations=include_transformations,
        n_adduct_rules=n_adduct_rules_used,
        t_start=t_start,
        relationship_frames=relationship_frames,
    )

    print(f"\n✅ [mzAnnotation/R] m/z 推定注释完成!")

    if sum(s["redundant_features"] for s in sample_stats.values()) == 0 and \
            sum(s["total_features"] for s in sample_stats.values()) > 0:
        print(f"\n💡 提示: 未检测到冗余特征。建议:")
        print(f"    - 放宽 ppm (当前 {ppm}) → 尝试 10-15")
        print(f"    - 放宽 mzabs (当前 {mzabs}) → 尝试 0.005-0.01")
        print(f"    - 检查极性设置 (当前 {polarity})")


def _mzannotation_python_impl(
    input_dir: str,
    output_dir: str,
    file_pattern: str = "*.csv",
    polarity: str = "positive",
    ppm: float = 5.0,
    mzabs: float = 0.001,
    max_annotations_per_feature: int = 5,
    include_isotopes: bool = True,
    include_transformations: bool = True,
    filter_redundant_adducts: bool = True,
    mass_range: Optional[Tuple[float, float]] = None,
    charge_range: Tuple[int, int] = (1, 3),
    min_oidscore: float = 0.3,
    max_features: int = 15000,
):
    """
    Python 回退实现（R 包不可用时使用）。

    基于 mzAnnotation 算法对高分辨质谱峰表进行 m/z 推定注释。

    mzAnnotation 的核心功能:
    1. 正向 m/z 计算 — 对每个推定分子质量计算所有加合物/同位素/转化的 m/z
    2. 反向分子质量计算 — 对每个观测 m/z 反推所有可能的分子质量
    3. 多假设排名 — 基于加合物频率、质量误差和先验知识对假设排序
    4. 冗余标记 — 标记可能为加合物/同位素/转化产物的特征
    5. 兼容数据库匹配

    算法流程:
    1. 加载峰表
    2. 对每个特征（观测 m/z），遍历所有加合物规则计算可能的分子质量
    3. 对每个计算出的分子质量，反向预测该分子的其他加合物形式
    4. 在峰表中搜索预测 m/z 的匹配 → 如果找到，则两个特征关联
    5. 基于规则 (oidscore, quasi, ips) 对关联关系排序
    6. 标记冗余特征（ips + 同位素 + 非准分子离子）
    7. 输出带注释的峰表

    特点:
    - 支持 40+ 种正离子加合物和 30+ 种负离子加合物
    - 支持同位素注释 (¹³C, ¹⁵N, ³⁴S, ³⁷Cl, ⁸¹Br, etc.)
    - 支持化学转化注释 (甲基化、乙酰化、葡萄糖醛酸化等)
    - 对高分辨质谱 (>40k FWHM) 数据效果最佳
    - 与 CAMERA 互补 — mzAnnotation 是纯质谱维度的注释

    参考:
        mzAnnotation R package, aberHRML/jasenfinch
        https://aberhrml.github.io/mzAnnotation/

    Parameters
    ----------
    input_dir : str
        输入目录，包含峰表 CSV 文件。
    output_dir : str
        输出目录。
    file_pattern : str, default="*.csv"
        峰表 CSV 文件匹配模式。
    polarity : str, default="positive"
        电离模式: "positive" 或 "negative"。
    ppm : float, default=5.0
        质量精度 (ppm)。HRMS 通常为 1-5 ppm。
    mzabs : float, default=0.001
        绝对 m/z 容差 (Da)。sub-ppm 级别，适合 Orbitrap/FT-ICR 数据。
    max_annotations_per_feature : int, default=5
        每个特征保留的最大注释数。
    include_isotopes : bool, default=True
        是否包含同位素注释。
    include_transformations : bool, default=True
        是否包含化学转化注释。
    filter_redundant_adducts : bool, default=True
        是否将非准分子离子特征标记为冗余。
    mass_range : tuple (min_mass, max_mass), optional
        分子质量的有效范围 (Da)。超过范围的假设被丢弃。
    charge_range : tuple (min_charge, max_charge), default=(1, 3)
        有效电荷范围。
    min_oidscore : float, default=0.3
        加合物的最小 oidscore。低的加合物（稀有或不合理）被丢弃。

    Outputs
    -------
    {output_dir}/
    ├── {sample}_mzannotation_annotated.csv  — 带注释的峰表
    ├── {sample}_mzannotation_hypotheses.csv — 所有注释假设
    ├── {sample}_mzannotation_redundant.csv  — 冗余特征列表
    ├── all_mzannotation_annotated.csv       — 合并注释峰表
    └── mzannotation_summary.txt             — 统计摘要
    """
    print(f"\n[mzAnnotation] 开始高分辨质谱 m/z 推定注释...")
    print(f"  输入目录: {input_dir}")
    print(f"  电离模式: {polarity}")
    print(f"  参数: ppm={ppm}, mzabs={mzabs}, max_annotations={max_annotations_per_feature}")
    print(f"      include_isotopes={include_isotopes}, "
          f"include_transformations={include_transformations}")

    t_start = time.time()

    if not os.path.isdir(input_dir):
        raise FileNotFoundError(f"输入目录不存在: {input_dir}")

    os.makedirs(output_dir, exist_ok=True)

    pol = "pos" if polarity == "positive" else "neg"
    adduct_rules = _EXTENDED_ADDUCT_RULES.get(pol, {})

    # 过滤加合物规则
    filtered_adduct_rules = {}
    for name, (nmol, charge, massdiff) in adduct_rules.items():
        # 检查电荷范围
        if abs(charge) < charge_range[0] or abs(charge) > charge_range[1]:
            continue
        oidscore = _mzannotation_oidscore(name)
        if oidscore < min_oidscore:
            continue
        filtered_adduct_rules[name] = (nmol, charge, massdiff, oidscore)

    print(f"  加载 {len(filtered_adduct_rules)} 条加合物规则")

    # 加载峰表
    peak_tables = _load_peak_tables_from_dir(input_dir, file_pattern)
    print(f"  加载 {len(peak_tables)} 个峰表")

    annotated_frames = []
    relationship_frames = []
    sample_stats = {}

    for sample_name, df in peak_tables.items():
        print(f"\n  --- 处理样本: {sample_name} ({len(df)} 个特征) ---")

        # —— 特征数过多时按强度取 top-N ——
        if len(df) > max_features:
            print(f"      ⚠️ 特征数 {len(df)} 超过 max_features={max_features}，按强度取 top-{max_features}")
            if "intensity" in df.columns:
                df = df.nlargest(max_features, "intensity")
            else:
                df = df.iloc[:max_features]
            df = df.reset_index(drop=True)
            print(f"      缩减至 {len(df)} 个特征")

        # ============================================
        # Step 1: 为每个特征生成注释假设
        # ============================================
        print(f"    [1/4] 生成 m/z 注释假设...")

        mz_array = df["mz"].values
        rt_array = df.get("rt", np.zeros(len(df))).values
        int_array = df.get("intensity", np.ones(len(df))).values

        # 构建 m/z 快速查找索引 (用于 Step 2 的特征对搜索)
        mz_sorted_indices = np.argsort(mz_array)
        mz_sorted = mz_array[mz_sorted_indices]

        # 预计算: 先生成单峰 base adduct 候选，再展开同位素/转化。
        # 这样避免为每个特征生成 39 × (1+9+20) ≈ 1170 个展开假设。
        # 注意: 关系对搜索使用全量 base 假设（all_base_hypotheses，不再 top-3 截断），
        # 使 python 回退能识别官方关系对中 [M+K]+/[M+Cl]-/[M+H-H2O] 等非 top 加合物；
        # 辅助 hypotheses CSV 仍走 top-3 展开截断；正式注释只取关系对证据。
        feature_to_hypotheses = defaultdict(list)
        all_hypotheses = []
        all_base_hypotheses = []

        for feat_idx in range(len(df)):
            obs_mz = mz_array[feat_idx]
            feat_hypotheses = []

            # 第一轮: 只生成 base adduct 假设
            for adduct_name, (nmol, charge, massdiff, oidscore) in filtered_adduct_rules.items():
                neutral_mass = ((obs_mz - massdiff) * abs(charge)) / nmol
                if neutral_mass <= 0:
                    continue
                if mass_range and (neutral_mass < mass_range[0] or neutral_mass > mass_range[1]):
                    continue

                feat_hypotheses.append({
                    "feature_idx": feat_idx,
                    "observed_mz": round(obs_mz, 6),
                    "adduct": adduct_name,
                    "neutral_mass": float(neutral_mass),
                    # 单峰反推再回算必然得到 0，不能作为观测误差。只有跨 feature
                    # 关系成立后，才由两侧 neutral mass 的差填充该字段。
                    "mass_error_ppm": np.nan,
                    "oidscore": oidscore,
                    "is_quasi": _is_quasi_adduct(adduct_name),
                    "is_ips": _is_ips_adduct(adduct_name),
                })

            all_base_hypotheses.extend(feat_hypotheses)

            # 单峰候选尚无观测误差，只按规则置信度排序。
            feat_hypotheses.sort(key=lambda h: -h["oidscore"])
            base_candidates = feat_hypotheses[:min(3, len(feat_hypotheses))]  # 最多 3 个 base

            expanded = []
            for base in base_candidates:
                expanded.append(base)
                nmol, charge, massdiff, oidscore = filtered_adduct_rules[base["adduct"]]

                # 仅对 top base adduct 展开同位素
                if include_isotopes:
                    for iso_name, iso_massdiff in _ISOTOPE_DIFFS.items():
                        iso_nm = (
                            ((obs_mz - massdiff) * abs(charge) - iso_massdiff) / nmol
                        )
                        if iso_nm <= 0:
                            continue
                        expanded.append({
                            "feature_idx": feat_idx,
                            "observed_mz": round(obs_mz, 6),
                            "adduct": f"{base['adduct']} + {iso_name}",
                            "neutral_mass": round(iso_nm, 4),
                            "mass_error_ppm": np.nan,
                            "oidscore": oidscore * 0.8,
                            "is_quasi": False,
                            "is_ips": True,
                        })

                # 仅对 top base adduct 展开化学转化
                if include_transformations:
                    for trans_name, trans_massdiff in _CHEMICAL_TRANSFORMATIONS.items():
                        trans_nm = (
                            ((obs_mz - massdiff) * abs(charge)) / nmol - trans_massdiff
                        )
                        if trans_nm <= 0:
                            continue
                        expanded.append({
                            "feature_idx": feat_idx,
                            "observed_mz": round(obs_mz, 6),
                            "adduct": f"{base['adduct']} + {trans_name}",
                            "neutral_mass": round(trans_nm, 4),
                            "mass_error_ppm": np.nan,
                            "oidscore": oidscore * 0.6,
                            "is_quasi": False,
                            "is_ips": True,
                        })

            # 截断到 max_annotations_per_feature
            expanded.sort(key=lambda h: -h["oidscore"])
            feature_to_hypotheses[feat_idx] = expanded[:max_annotations_per_feature]
            all_hypotheses.extend(expanded[:max_annotations_per_feature])

        n_hyp = len(all_hypotheses)
        print(f"      生成 {n_hyp} 个注释假设 "
              f"(平均 {n_hyp/max(len(df), 1):.1f} 个/特征)")

        # ============================================
        # Step 2: 搜索峰表中的相关特征对
        # ============================================
        print(f"    [2/4] 搜索相关特征对...")

        # 对全量 base 假设按中性质量排序，用滑动窗口搜索关系。
        # 不使用 round(mass, 1) 分桶，否则合法关系会在 x.x5 边界被漏掉。
        sorted_hypotheses = sorted(all_base_hypotheses, key=lambda h: h["neutral_mass"])
        feature_pairs = []  # (base_idx, paired_idx, neutral_mass, adduct_a, adduct_b)
        for i, hyp_a in enumerate(sorted_hypotheses):
            nm_a = hyp_a["neutral_mass"]
            for hyp_b in sorted_hypotheses[i + 1:]:
                nm_b = hyp_b["neutral_mass"]
                tolerance = max(mzabs, ppm * nm_b / 1e6)
                if nm_b - nm_a > tolerance:
                    break
                if hyp_a["feature_idx"] == hyp_b["feature_idx"]:
                    continue
                if hyp_a["observed_mz"] == hyp_b["observed_mz"]:
                    continue
                fa, fb = hyp_a["feature_idx"], hyp_b["feature_idx"]
                mean_nm = (nm_a + nm_b) / 2
                relationship_error_ppm = (nm_b - nm_a) / mean_nm * 1e6
                feature_pairs.append({
                    "feature_a": fa,
                    "feature_b": fb,
                    "neutral_mass": round(mean_nm, 4),
                    "neutral_mass_a": nm_a,
                    "neutral_mass_b": nm_b,
                    "adduct_a": hyp_a["adduct"],
                    "adduct_b": hyp_b["adduct"],
                    "mass_error_ppm": relationship_error_ppm,
                    "hypothesis_a": hyp_a,
                    "hypothesis_b": hyp_b,
                })

        # 去重
        seen_pairs = set()
        unique_pairs = []
        for pair in feature_pairs:
            # 同一对观测峰可能存在多个不同的加合物解释；只去掉完全对称的重复
            # 关系，不能按 feature pair 粗暴压成一条，否则 best_adduct 取决于规则
            # 遍历顺序，且会丢失官方 relationshipCalculator 返回的合法候选。
            pair_key = tuple(sorted((
                (pair["feature_a"], pair["adduct_a"]),
                (pair["feature_b"], pair["adduct_b"]),
            )))
            if pair_key not in seen_pairs:
                seen_pairs.add(pair_key)
                unique_pairs.append(pair)

        # 只有去重后的跨 feature 关系才是正式注释证据。候选 CSV 仍保留单峰假设，
        # 但仅给参与关系的候选写入由两侧 neutral mass 差得到的观测误差。
        confirmed_by_feature = defaultdict(list)
        for pair in unique_pairs:
            error_ppm = pair["mass_error_ppm"]
            for side in ("a", "b"):
                feat_idx = pair[f"feature_{side}"]
                hypothesis = pair[f"hypothesis_{side}"]
                previous_error = hypothesis["mass_error_ppm"]
                if pd.isna(previous_error) or error_ppm < previous_error:
                    hypothesis["mass_error_ppm"] = error_ppm
                confirmed = dict(hypothesis)
                confirmed["mass_error_ppm"] = error_ppm
                confirmed_by_feature[feat_idx].append(confirmed)

        print(f"      找到 {len(unique_pairs)} 对相关特征")

        relationship_rows = []
        feature_ids_for_relationships = df["feature_id"].astype(str).tolist()
        for pair in unique_pairs:
            a, b = pair["feature_a"], pair["feature_b"]
            error_da = abs(pair["neutral_mass_a"] - pair["neutral_mass_b"])
            relationship_rows.append({
                "sample": sample_name,
                "feature_id1": feature_ids_for_relationships[a],
                "feature_id2": feature_ids_for_relationships[b],
                "m/z1": float(mz_array[a]),
                "m/z2": float(mz_array[b]),
                "Adduct1": _official_adduct_notation(pair["adduct_a"]),
                "Adduct2": _official_adduct_notation(pair["adduct_b"]),
                "Isotope1": np.nan,
                "Isotope2": np.nan,
                "Transformation1": np.nan,
                "Transformation2": np.nan,
                "Error": error_da,
                "Error_ppm": pair["mass_error_ppm"],
            })

        # ============================================
        # Step 3: 排名和冗余标记
        # ============================================
        print(f"    [3/4] 排名和冗余特征标记...")

        # 为每个特征选择最佳注释
        feature_best_annotation = {}
        feature_is_redundant = np.zeros(len(df), dtype=bool)
        feature_adduct_label = [""] * len(df)
        feature_neutral_mass = [np.nan] * len(df)
        feature_num_annotations = [0] * len(df)

        for feat_idx, hypotheses in confirmed_by_feature.items():
            supported = sorted(
                hypotheses,
                key=lambda h: (not h["is_quasi"], h["mass_error_ppm"], -h["oidscore"]),
            )[:max_annotations_per_feature]
            feature_num_annotations[feat_idx] = len(supported)
            if supported:
                best = supported[0]
                feature_best_annotation[feat_idx] = best
                feature_adduct_label[feat_idx] = best["adduct"]
                feature_neutral_mass[feat_idx] = round(best["neutral_mass"], 4)

        # 额外冗余规则（对齐 R 路径语义，用关系对中的具体 adduct 判定）:
        # 1. 关系对规则: 对中非准分子离子成员且强度 < 对方 0.8× → 冗余
        pair_nonquasi_reasons = set()
        pair_ips_reasons = set()
        coeluting_pair_adducts = defaultdict(set)
        for pair in unique_pairs:
            a, b = pair["feature_a"], pair["feature_b"]
            aa, ab = pair["adduct_a"], pair["adduct_b"]
            if abs(rt_array[a] - rt_array[b]) > _MZANN_REDUNDANCY_RT_TOLERANCE_SECONDS:
                continue
            coeluting_pair_adducts[a].add(aa)
            coeluting_pair_adducts[b].add(ab)
            if aa and not _is_quasi_adduct(aa) and int_array[a] < int_array[b] * 0.8:
                feature_is_redundant[a] = True
                pair_nonquasi_reasons.add(a)
            if ab and not _is_quasi_adduct(ab) and int_array[b] < int_array[a] * 0.8:
                feature_is_redundant[b] = True
                pair_nonquasi_reasons.add(b)
        # 2. 源内产物规则: 特征在其关系对中以单分子中性丢失源内产物（H-H2O/
        #    H-NH3/H-FA）出现 → 冗余（对应 R 路径 best_adduct 为 ips 的判定）。
        #    注意只用 _is_ips_neutral_loss_adduct 而非 _is_ips_adduct：多聚体
        #    （[2M/[3M）假设是每个特征都会生成的（把自身当另一分子的二聚体），
        #    在 0.1 Da 中性质量桶内易与弱特征的多聚体假设虚假配对，误标主分子离子。
        if filter_redundant_adducts:
            for idx, ads in coeluting_pair_adducts.items():
                if any(_is_ips_neutral_loss_adduct(x) for x in ads):
                    feature_is_redundant[idx] = True
                    pair_ips_reasons.add(idx)

        n_redundant = feature_is_redundant.sum()
        n_annotated = sum(1 for h in feature_adduct_label if h)
        print(f"      注释 {n_annotated} 个特征, 标记 {n_redundant} 个冗余")

        # ============================================
        # Step 4: 构建输出
        # ============================================
        print(f"    [4/4] 构建带注释的峰表...")

        df_out = df.copy()
        df_out["best_adduct"] = feature_adduct_label
        df_out["neutral_mass"] = feature_neutral_mass
        df_out["num_annotations"] = feature_num_annotations
        df_out["is_redundant"] = feature_is_redundant

        # 冗余原因（合并关系对判定原因 + 显示最佳假设判定原因，去重保序）
        redundancy_reason = [""] * len(df)
        for feat_idx in range(len(df)):
            if not feature_is_redundant[feat_idx]:
                continue
            reasons = []
            if feat_idx in pair_ips_reasons:
                reasons.append("in_source_product")
            if feat_idx in pair_nonquasi_reasons:
                reasons.append("non_quasi_molecular_ion")
            if feat_idx in feature_best_annotation:
                hyp = feature_best_annotation[feat_idx]
                if hyp["is_ips"] and feat_idx not in pair_ips_reasons:
                    reasons.append("in_source_product")
                if "isotope" in hyp["adduct"].lower() or any(
                    iso in hyp["adduct"] for iso in _ISOTOPE_DIFFS
                ):
                    reasons.append("isotope")
                if any(trans in hyp["adduct"] for trans in _CHEMICAL_TRANSFORMATIONS):
                    reasons.append("transformation_product")
                if not hyp["is_quasi"] and feat_idx not in pair_nonquasi_reasons:
                    reasons.append("non_quasi_molecular_ion")
            redundancy_reason[feat_idx] = ";".join(dict.fromkeys(reasons)) if reasons else "low_intensity_adduct"
        df_out["redundancy_reason"] = redundancy_reason

        # 保存所有假设（Python 回退辅助文件；契约文件由 _mzannotation_build_outputs 统一写出）
        if all_hypotheses:
            hyp_df = pd.DataFrame(all_hypotheses)
            hyp_csv = os.path.join(output_dir, f"{sample_name}_mzannotation_hypotheses.csv")
            hyp_df.to_csv(hyp_csv, index=False)
            print(f"      ✅ {hyp_csv}")

        # 统计
        n_total = len(df)
        n_adduct_types = len(set(feature_adduct_label)) - (1 if "" in feature_adduct_label else 0)

        sample_stats[sample_name] = {
            "total_features": n_total,
            "annotated_features": n_annotated,
            "adduct_types": n_adduct_types,
            "feature_pairs": len(unique_pairs),
            "redundant_features": n_redundant,
            "non_redundant_features": n_total - n_redundant,
            "total_hypotheses": len(all_hypotheses),
        }

        annotated_frames.append((sample_name, df_out))
        relationships_df = pd.DataFrame(relationship_rows)
        relationships_df.attrs["sample"] = sample_name
        relationship_frames.append(relationships_df)

        print(f"      统计: {n_total} 个特征 → {n_annotated} 个被注释, "
              f"{n_redundant} 个冗余 ({100*n_redundant/max(n_total,1):.1f}%), "
              f"{len(unique_pairs)} 对相关")

    # ============================================
    # 契约输出（逐样本 annotated/redundant + 合并表 + 摘要，与 R 适配器共用）
    # ============================================
    _mzannotation_build_outputs(
        output_dir=output_dir,
        input_dir=input_dir,
        annotated_frames=annotated_frames,
        sample_stats=sample_stats,
        polarity=polarity,
        ppm=ppm,
        mzabs=mzabs,
        max_annotations_per_feature=max_annotations_per_feature,
        include_isotopes=include_isotopes,
        include_transformations=include_transformations,
        n_adduct_rules=len(filtered_adduct_rules),
        t_start=t_start,
        relationship_frames=relationship_frames,
    )

    print(f"\n✅ [mzAnnotation] m/z 推定注释完成!")

    if (sum(s["redundant_features"] for s in sample_stats.values()) == 0
            and sum(s["total_features"] for s in sample_stats.values()) > 0):
        print(f"\n💡 提示: 未检测到冗余特征。建议:")
        print(f"    - 放宽 ppm (当前 {ppm}) → 尝试 10-15")
        print(f"    - 放宽 mzabs (当前 {mzabs}) → 尝试 0.005-0.01")
        print(f"    - 检查极性设置 (当前 {polarity})")
        print(f"    - 考虑增加 charge_range (当前 {charge_range})")


# =============================================================================
# 辅助函数：从冗余过滤结果生成去冗余特征表
# =============================================================================

def _build_redundancy_filtered_feature_table(
    input_dir: str,
    camera_dir: str,
    ramclust_dir: str,
    output_dir: str,
    file_pattern: str = "*.csv",
):
    """
    基于 CAMERA 和 RAMClust 的冗余分析结果，从原始 XCMS 特征表中移除冗余特征，
    生成供 KNN 缺失值填补等下游步骤使用的去冗余特征表。

    过滤规则:
    1. CAMERA: 移除 is_redundant=True 或 is_ips=True 的特征
    2. RAMClust: 每个聚类只保留 is_main_peak=True 的特征;
       若无主峰标记，保留聚类中平均强度最高的特征

    Parameters
    ----------
    input_dir : str
        原始 XCMS 特征表所在目录（含 feature_table.csv）。
    camera_dir : str
        CAMERA 输出目录（含 all_camera_annotated.csv）。
    ramclust_dir : str
        RAMClust 输出目录（含 ramclust_clusters.csv）。
    output_dir : str
        输出去冗余特征表的目录。
    file_pattern : str
        峰表文件匹配模式。
    """
    import pandas as pd

    # 1. 加载原始 XCMS 特征表
    csv_files = sorted(glob.glob(os.path.join(input_dir, file_pattern)))
    if not csv_files:
        print("    未找到 XCMS 特征表，跳过去冗余生成")
        return

    original_df = None
    for f in csv_files:
        df, samples = normalize_feature_table(read_table(f), require_samples=False)
        if samples:
            original_df = df
            break

    if original_df is None:
        # 没检测到合并表 → 不做处理
        print("    未检测到合并特征表格式，跳过去冗余生成")
        return

    # 确保 feature_id 列名一致
    fid_col = "feature_id" if "feature_id" in original_df.columns else original_df.columns[0]
    print(f"    原始特征数: {len(original_df)}")

    redundant_ids: set = set()
    removed_by_camera = 0
    removed_by_ramclust = 0

    # 2. CAMERA 冗余特征
    camera_csv = os.path.join(camera_dir, "all_camera_annotated.csv")
    if os.path.exists(camera_csv):
        camera_df = read_table(camera_csv)
        if fid_col in camera_df.columns:
            # is_redundant 列
            if "is_redundant" in camera_df.columns:
                cam_red = set(camera_df.loc[camera_df["is_redundant"] == True, fid_col])
                redundant_ids.update(cam_red)
                removed_by_camera = len(cam_red)
            # is_ips 列
            if "is_ips" in camera_df.columns:
                cam_ips = set(camera_df.loc[camera_df["is_ips"] == True, fid_col])
                redundant_ids.update(cam_ips)
            print(f"    CAMERA 标记冗余: {removed_by_camera} (is_redundant) + {len([c for c in camera_df.get('is_ips', []) if c])} (is_ips)")
        else:
            print(f"    ⚠️ CAMERA 注释表缺少 {fid_col} 列")
    else:
        print(f"    ⚠️ CAMERA 注释表不存在: {camera_csv}")

    # 3. RAMClust 聚类 → 每聚类只保留主峰
    ramclust_csv = os.path.join(ramclust_dir, "ramclust_clusters.csv")
    if os.path.exists(ramclust_csv):
        rc_df = read_table(ramclust_csv)
        if fid_col in rc_df.columns and "cluster" in rc_df.columns:
            clustered = rc_df[rc_df["cluster"] >= 0]  # cluster >= 0 表示已聚类
            if len(clustered) > 0:
                for cluster_id, group in clustered.groupby("cluster"):
                    if "is_main_peak" in group.columns:
                        main_peaks = group[group["is_main_peak"] == True]
                    else:
                        main_peaks = pd.DataFrame()

                    if len(main_peaks) > 0:
                        # 有主峰标记 → 保留主峰，移除同一聚类中非主峰
                        main_ids = set(main_peaks[fid_col])
                        non_main = set(group[fid_col]) - main_ids
                        redundant_ids.update(non_main)
                        removed_by_ramclust += len(non_main)
                    # 若无主峰标记，不移除（保留全部聚类内特征）
            print(f"    RAMClust 聚类冗余: {removed_by_ramclust} 个非主峰特征")
        else:
            print(f"    ⚠️ RAMClust 聚类表缺少必要列")
    else:
        print(f"    ⚠️ RAMClust 聚类表不存在: {ramclust_csv}")

    # 4. 生成去冗余特征表
    total_redundant = len(redundant_ids)
    if total_redundant > 0:
        keep_mask = ~original_df[fid_col].isin(redundant_ids)
        filtered_df = original_df[keep_mask].copy()
        print(f"    移除冗余特征: {total_redundant}")
        print(f"    去冗余后特征数: {len(filtered_df)}")
    else:
        filtered_df = original_df.copy()
        print(f"    无冗余特征被标记，保留全部 {len(filtered_df)} 个特征")

    output_path = os.path.join(output_dir, "feature_table_redundancy_filtered.csv")
    filtered_df.to_csv(output_path, index=False)
    print(f"    ✅ 去冗余特征表: {output_path}")

    # 同时保存为 feature_table.csv，供下游 KNN 等工具直接读取
    compat_path = os.path.join(output_dir, "feature_table.csv")
    filtered_df.to_csv(compat_path, index=False)
    print(f"    ✅ 兼容副本 (供下游工具): {compat_path}")

    # 5. 输出过滤摘要
    summary_path = os.path.join(output_dir, "redundancy_filtering_summary.txt")
    with open(summary_path, "w", encoding="utf-8") as f:
        f.write(f"Redundancy Filtering Summary\n")
        f.write(f"{'=' * 50}\n")
        f.write(f"Input features: {len(original_df)}\n")
        f.write(f"Redundant features removed: {total_redundant}\n")
        f.write(f"  - CAMERA (is_redundant/ips): {removed_by_camera}\n")
        f.write(f"  - RAMClust (non-main-peak): {removed_by_ramclust}\n")
        f.write(f"Features after filtering: {len(filtered_df)}\n")
        f.write(f"Reduction: {total_redundant / len(original_df) * 100:.1f}%\n")
        f.write(f"Output: {output_path}\n")
    print(f"    ✅ 过滤摘要: {summary_path}")


# =============================================================================
# 冗余特征过滤 — 综合管线
# =============================================================================

def redundant_feature_filtering_pipeline_impl(
    input_dir: str,
    output_dir: str,
    file_pattern: str = "*.csv",
    polarity: str = "positive",
    camera_kwargs: Optional[Dict] = None,
    mzannotation_kwargs: Optional[Dict] = None,
    ramclust_kwargs: Optional[Dict] = None,
):
    """
    运行完整的冗余特征过滤管线：CAMERA → mzAnnotation → RAMClust。

    管线将依次执行:
    1. CAMERA — 假谱图分组 + 同位素注释 + 加合物注释 + 中性丢失
    2. mzAnnotation — 高分辨 m/z 推定注释 (基于精确质量)
    3. RAMClust — 基于相似性的特征聚类 (需多样本)

    最后生成去冗余后的特征表（feature_table_redundancy_filtered.csv），供下游分析使用。

    Parameters
    ----------
    input_dir : str
        输入目录，包含峰表 CSV 文件。
    output_dir : str
        输出根目录。各工具结果保存在子目录中。
    file_pattern : str, default="*.csv"
        峰表文件匹配模式。
    polarity : str, default="positive"
        电离模式。
    camera_kwargs : dict, optional
        传递给 CAMERA 的额外参数。
    mzannotation_kwargs : dict, optional
        传递给 mzAnnotation 的额外参数。
    ramclust_kwargs : dict, optional
        传递给 RAMClust 的额外参数。

    Outputs
    -------
    {output_dir}/
    ├── camera/             — CAMERA 结果
    ├── mzannotation/       — mzAnnotation 结果
    ├── ramclust/           — RAMClust 结果
    ├── feature_table_redundancy_filtered.csv  — 去冗余后的特征表
    └── redundancy_filtering_summary.txt       — 冗余过滤摘要
    """
    print(f"\n{'=' * 70}")
    print(f"  冗余特征过滤综合管线")
    print(f"  CAMERA → mzAnnotation → RAMClust")
    print(f"{'=' * 70}")
    print(f"  输入目录: {input_dir}")
    # 归一化电离模式（见 _normalize_polarity）。本工具的 CAMERA 阶段在下方
    # 直接调用 redundant_feature_filtering_camera_impl(**camera_args)，绕过 MCP
    # 边界；且 camera_kwargs（来自 camera_kwargs_json）可覆盖 polarity。
    # 因此归一化必须在此处做，且子 kwargs 里的 polarity 要单独处理。
    polarity = _normalize_polarity(polarity)
    print(f"  电离模式: {polarity}")

    t_start = time.time()

    os.makedirs(output_dir, exist_ok=True)

    camera_dir = os.path.join(output_dir, "camera")
    mzannotation_dir = os.path.join(output_dir, "mzannotation")
    ramclust_dir = os.path.join(output_dir, "ramclust")

    # ---- CAMERA ----
    print(f"\n{'─' * 50}")
    print(f"  阶段 1/3: CAMERA 假谱图注释")
    print(f"{'─' * 50}")
    try:
        camera_args = {
            "input_dir": input_dir,
            "output_dir": camera_dir,
            "file_pattern": file_pattern,
            "polarity": polarity,
        }
        if camera_kwargs:
            camera_kwargs = dict(camera_kwargs)
            if "polarity" in camera_kwargs:
                camera_kwargs["polarity"] = _normalize_polarity(camera_kwargs["polarity"])
            camera_args.update(camera_kwargs)
        redundant_feature_filtering_camera_impl(**camera_args)
    except ValueError:
        # 参数校验类错误（含 _normalize_polarity 的非法值）：必须上抛，不得降级为警告。
        # 静默继续会产出"未经 CAMERA 去冗余"的结果，且错误只留在 stdout——
        # run_20260916_161223 的教训正是静默失败最危险。
        raise
    except Exception as e:
        print(f"  ⚠️ CAMERA 失败: {e}，继续下一阶段...")

    # ---- mzAnnotation ----
    print(f"\n{'─' * 50}")
    print(f"  阶段 2/3: mzAnnotation 精确质量注释")
    print(f"{'─' * 50}")
    try:
        mzann_args = {
            "input_dir": input_dir,
            "output_dir": mzannotation_dir,
            "file_pattern": file_pattern,
            "polarity": polarity,
        }
        if mzannotation_kwargs:
            mzann_args.update(mzannotation_kwargs)
        redundant_feature_filtering_mzannotation_impl(**mzann_args)
    except ValueError:
        raise  # 参数校验类错误上抛，理由同 CAMERA 阶段
    except Exception as e:
        print(f"  ⚠️ mzAnnotation 失败: {e}，继续下一阶段...")

    # ---- RAMClust ----
    print(f"\n{'─' * 50}")
    print(f"  阶段 3/3: RAMClust 特征聚类")
    print(f"{'─' * 50}")
    try:
        ramclust_args = {
            "input_dir": input_dir,
            "output_dir": ramclust_dir,
            "file_pattern": file_pattern,
        }
        if ramclust_kwargs:
            ramclust_args.update(ramclust_kwargs)
        redundant_feature_filtering_ramclust_impl(**ramclust_args)
    except ValueError:
        raise  # 参数校验类错误上抛，理由同 CAMERA 阶段
    except Exception as e:
        print(f"  ⚠️ RAMClust 失败: {e}，继续...")


    # ---- 生成去冗余后的特征表 ----
    print(f"\n{'─' * 50}")
    print(f"  生成去冗余特征表")
    print(f"{'─' * 50}")
    try:
        _build_redundancy_filtered_feature_table(
            input_dir=input_dir,
            camera_dir=camera_dir,
            ramclust_dir=ramclust_dir,
            output_dir=output_dir,
            file_pattern=file_pattern,
        )
    except Exception as e:
        print(f"  ⚠️ 生成去冗余特征表失败: {e}")

    # 综合报告
    t_elapsed = time.time() - t_start
    print(f"\n{'=' * 70}")
    print(f"  管线完成! 总运行时间: {t_elapsed:.1f} 秒")
    print(f"  结果目录: {output_dir}")
    print(f"{'=' * 70}\n")


# =============================================================================

if __name__ == "__main__":
    base = os.environ.get(
        "MOA_OUTPUT_DIR",
        os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..", "..", "outputspace")),
    )

    # 测试 CAMERA — 假谱图注释 + 冗余特征识别
    # print("\n" + "=" * 70)
    # print("  测试: CAMERA 冗余特征过滤")
    # print("=" * 70)
    # redundant_feature_filtering_camera_impl(
    #     input_dir=f"{base}/peak_detection/kpic_results",
    #     output_dir=f"{base}/redundant_feature_filtering/camera_results",
    #     polarity="positive",
    #     ppm=10.0,
    #     mzabs=0.01,
    #     perfwhm=0.6,
    #     cor_eic_th=0.75,
    # )

    # 测试 mzAnnotation — 高分辨 m/z 推定注释
    print("\n" + "=" * 70)
    print("  测试: mzAnnotation 精确质量注释")
    print("=" * 70)
    redundant_feature_filtering_mzannotation_impl(
        input_dir=f"{base}/peak_detection/kpic_results",
        output_dir=f"{base}/redundant_feature_filtering/mzannotation_results",
        polarity="positive",
        ppm=5.0,
        include_isotopes=True,
        include_transformations=True,
        filter_redundant_adducts=True,
    )

    # 测试 RAMClust — 基于分析行为的特征聚类
    # print("\n" + "=" * 70)
    # print("  测试: RAMClust 特征聚类")
    # print("=" * 70)
    # redundant_feature_filtering_ramclust_impl(
    #     input_dir=f"{base}/peak_detection/kpic_results",
    #     output_dir=f"{base}/redundant_feature_filtering/ramclust_results",
    #     st=5.0,
    #     sr=0.5,
    #     maxt=2.0,
    #     deep_split=2,
    #     min_module_size=2,
    #     cor_method="pearson",
    #     normalize_method="TIC",
    # )

    # 完整管线
    # print("\n" + "=" * 70)
    # print("  测试: 完整冗余特征过滤管线")
    # print("=" * 70)
    # redundant_feature_filtering_pipeline_impl(
    #     input_dir=f"{base}/peak_detection/kpic_results",
    #     output_dir=f"{base}/redundant_feature_filtering/pipeline_results",
    #     polarity="positive",
    # )

    # print("\nredundant_feature_filtering.py — 冗余特征过滤与注释工具模块已就绪。")
    # print("可用工具: CAMERA | RAMClust | mzAnnotation")
    # print("可用管线: redundant_feature_filtering_pipeline_impl")
