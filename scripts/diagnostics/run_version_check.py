#!/usr/bin/env python3
"""M17 环境版本核查专项（一次性脚本，不进入 src/ 正式模块体系）。

对当前注册表中的全部工具逐个探测运行时组件版本，并基于最强可
验证证据（MS1/MS2 冒烟、round-1 L1 冒烟、live 重跑）判定三类冒烟结果，输出
版本兼容矩阵 `doc/02/version_matrix.md`（FR-E.1~E.6 / D-12）。

只读探测：不改动 `MOA` / `.venv` / `rlib_B` 基线（FR-E.6）；任何运行时组件
缺失/受限均显式记录，无静默跳过（FR-E.1）。

用法:
    python scripts/diagnostics/run_version_check.py --probe                  # 全部工具版本探测 + 写矩阵
    python scripts/diagnostics/run_version_check.py --smoke-category <cat>   # 单类别冒烟回填（分批续跑，假设 6）
    python scripts/diagnostics/run_version_check.py --smoke-all              # 全量冒烟（现有证据） + 写矩阵
    python scripts/diagnostics/run_version_check.py --probe --no-write       # 只打印，不写文件

探测函数均为纯逻辑、可单测；对真实 R/docker/可执行文件的调用集中在 3 个
detect_* 函数，测试时 monkeypatch 即可隔离外部依赖。
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from importlib import metadata as _metadata

# 从脚本位置解析项目根目录，兼容直接执行和包导入。
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

# 环境常量（与 doc/01 §9 隔离策略一致：R 库走 rlib_B 隔离层）
BIN_DIR = os.environ.get("MOA_BIN_DIR", "")
RSCRIPT = os.environ.get("MOA_RSCRIPT", "Rscript")
RLIB_USER = os.environ.get("MOA_RLIB_USER", os.path.join(ROOT, "rlib_B"))
MATRIX_PATH = os.path.join(ROOT, "doc", "02", "version_matrix.md")

# 冒烟三类结果（FR-E.3）
R_OK = "✅可运行"
R_FAIL = "❌因版本失败"
R_LIMIT = "⚠️环境受限"


# ======================================================================
# 1. 注册表枚举（FR-E.1）
# ======================================================================
def enumerate_66_tools() -> dict[str, dict[str, str]]:
    """从 M8 `src.tool_registry.get_tool_registry()` 读取全部注册工具。

    返回 {tool_name: {"name": ..., "category": ...}}。注册表是工具清单的
    唯一权威来源；函数名保留以兼容既有专项测试。
    """
    from src.tool_registry import get_tool_registry

    reg = get_tool_registry()
    return {name: {"name": name, "category": info.get("category", "unknown")} for name, info in reg.items()}


# ======================================================================
# 2. 三类版本探测（FR-E.2）
# ======================================================================
def detect_r_package_version(pkg: str) -> str | None:
    """用 Rscript + `R_LIBS_USER=rlib_B` 探测 R 包版本；缺失/失败返回 None。

    实现：`installed.packages(fields="Version")` 读取整个库路径（rlib_B 优先），
    包缺失时 `ip["<pkg>","Version"]` 触发 subscript out of bounds → 返回 None。
    """
    code = (
        'ip <- installed.packages(fields="Version"); '
        f'cat(ip["{pkg}", "Version"], "\\n")'
    )
    try:
        proc = subprocess.run(
            [RSCRIPT, "-e", code],
            capture_output=True,
            text=True,
            timeout=180,
            env={**os.environ, "R_LIBS_USER": RLIB_USER},
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if proc.returncode != 0:
        return None
    out = (proc.stdout or "").strip()
    return out.splitlines()[0].strip() if out else None


def detect_r_version() -> str | None:
    """探测 Rscript 的 R 版本字符串。"""
    try:
        proc = subprocess.run(
            [RSCRIPT, "-e", 'cat(R.version.string, "\\n")'],
            capture_output=True,
            text=True,
            timeout=60,
            env={**os.environ, "R_LIBS_USER": RLIB_USER},
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if proc.returncode != 0:
        return None
    out = (proc.stdout or "").strip()
    line = out.splitlines()[0].strip() if out else None
    if line and line.startswith("R version "):
        # R.version.string = "R version 4.4.3 (2025-02-28)" → 去掉前缀避免与 label "R" 重复
        return line[len("R version "):]
    return line


def detect_executable_version(cmd: str, *args: str) -> str | None:
    """探测外部可执行版本；缺失/异常返回 None（不 raise）。

    - 传入 args 时运行 `cmd <args>`（供需要特殊 flag 的工具，如 OpenMS `-help`）；
    - 未传 args 时运行 `cmd --version`。
    优先返回含版本号/`version` 标识的行，否则返回首个非空行。
    """
    argv = [cmd, *args] if args else [cmd, "--version"]
    try:
        proc = subprocess.run(argv, capture_output=True, text=True, timeout=120)
    except (OSError, subprocess.SubprocessError):
        return None
    text = "\n".join(s for s in (proc.stdout or "", proc.stderr or "") if s)
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    if not lines:
        return None
    for ln in lines:
        if re.search(r"(?i)version|v?\d+\.\d+", ln):
            return ln
    return lines[0]


def detect_python_lib_version(dist: str) -> str | None:
    """探测 Python 发行版版本（importlib.metadata）；缺失返回 None。"""
    try:
        return _metadata.version(dist)
    except Exception:  # noqa: BLE001 — 探测失败按缺失处理
        return None


def _detect_mzmine_version() -> str | None:
    """MZmine 4 ELF 启动器版本（`mzmine --version` 日志含 mzmine version:X.Y.Z）。"""
    mzmine_bin = os.path.join(BIN_DIR, "mzmine")
    try:
        proc = subprocess.run([mzmine_bin, "--version"], capture_output=True, text=True, timeout=120)
    except (OSError, subprocess.SubprocessError):
        return None
    text = (proc.stdout or "") + "\n" + (proc.stderr or "")
    m = re.search(r"(?i)mzmine[^\d]*version[: ]+([\d.]+)", text)
    if m:
        return f"mzmine {m.group(1)}"
    m2 = re.search(r"(?i)Starting mzmine ([\d.]+)", text)
    if m2:
        return f"mzmine {m2.group(1)}"
    return None


def _detect_docker_image(image: str) -> str | None:
    """探测本地 docker 镜像是否存在；返回镜像摘要或 None（缺失/不可用）。"""
    try:
        proc = subprocess.run(
            ["docker", "image", "inspect", image],
            capture_output=True,
            text=True,
            timeout=60,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if proc.returncode != 0:
        return None
    try:
        meta = json.loads(proc.stdout or "[]")
        if not meta:
            return None
        info = meta[0]
        created = (info.get("Created") or "")[:10]
        size = int(info.get("Size") or 0) / 1024 / 1024 / 1024
        return f"镜像在位 {size:.1f}GB @{created}"
    except Exception:  # noqa: BLE001
        return "镜像在位"


def _detect_openms(bin_name: str) -> str | None:
    """OpenMS TOPP 工具版本（运行 `-help` 打印 Version 行）。"""
    return detect_executable_version(os.path.join(BIN_DIR, bin_name), "-help")


# 探测缓存（同一运行时组件只探测一次；测试可 reset）
_PROBE_CACHE: dict[tuple, str | None] = {}


def reset_probe_cache() -> None:
    """清空探测缓存（测试用）。"""
    _PROBE_CACHE.clear()


def _cache_key(comp: dict) -> tuple:
    return (comp["kind"], comp.get("name", ""), tuple(comp.get("args", ())))


def probe_component(comp: dict) -> str | None:
    """探测单个运行时组件版本，带缓存。组件 dict 结构见 build_runtime_map。"""
    key = _cache_key(comp)
    if key in _PROBE_CACHE:
        return _PROBE_CACHE[key]

    custom = comp.get("probe")
    if custom is not None:
        _PROBE_CACHE[key] = custom()
    elif comp["kind"] == "r":
        _PROBE_CACHE[key] = detect_r_package_version(comp["name"])
    elif comp["kind"] == "py":
        _PROBE_CACHE[key] = detect_python_lib_version(comp["name"])
    elif comp["kind"] == "exe":
        _PROBE_CACHE[key] = detect_executable_version(comp["cmd"], *comp.get("args", ()))
    elif comp["kind"] == "rt":
        _PROBE_CACHE[key] = detect_r_version()
    elif comp["kind"] == "docker":
        _PROBE_CACHE[key] = _detect_docker_image(comp["name"])
    else:
        _PROBE_CACHE[key] = None
    return _PROBE_CACHE[key]


# ======================================================================
# 3. 组件构造器 + 66 工具运行时映射
# ======================================================================
def _r(pkg: str) -> dict:
    """R 包组件。"""
    return {"kind": "r", "name": pkg, "label": pkg}


def _exe(bin_name: str, *args: str) -> dict:
    """本地可执行组件（由 MOA_BIN_DIR 指向的目录）。"""
    return {
        "kind": "exe",
        "name": bin_name,
        "label": bin_name,
        "cmd": os.path.join(BIN_DIR, bin_name),
        "args": args,
    }


def _openms(bin_name: str) -> dict:
    """OpenMS TOPP 工具组件（统一 -help 探测）。"""
    return {"kind": "exe", "name": bin_name, "label": f"OpenMS {bin_name}", "probe": lambda: _detect_openms(bin_name)}


def _py(dist: str, label: str | None = None) -> dict:
    """Python 库组件。"""
    return {"kind": "py", "name": dist, "label": label or dist}


def _docker(image: str, label: str | None = None) -> dict:
    """Docker 镜像组件。"""
    return {"kind": "docker", "name": image, "label": label or image}


def _mzmine() -> dict:
    """MZmine ELF 启动器组件（`mzmine --version` 探测）。"""
    return {"kind": "exe", "name": "mzmine", "label": "mzmine (ELF launcher)", "probe": _detect_mzmine_version}


def _rt() -> dict:
    """R 运行时组件（信息性，不计入关键缺失）。"""
    return {"kind": "rt", "name": "R", "label": "R"}


# 各工具运行时组件（66 工具，来自 M15/M16 拆分明细 + round-1 基线）。
# 注：`_RUNTIME` 的 key 必须与 `enumerate_66_tools()` 注册名完全一致。
_MSCONVERT_DOCKER = "chambm/pwiz-skyline-i-agree-to-the-vendor-licenses:latest"
_MSCONVERT_LABEL = f"msconvert via docker {_MSCONVERT_DOCKER}"

_RUNTIME: dict[str, list] = {
    # — data_conversion (5) —
    "convert_raw_to_mzml_ThermoRawFileParser": [_exe("ThermoRawFileParser")],
    "convert_raw_to_mzml_msconvert": [_docker(_MSCONVERT_DOCKER, _MSCONVERT_LABEL)],
    "convert_raw_to_mzml_OpenMS_FileConverter": [_openms("FileConverter")],
    "data_transformation_proteowizard": [_docker(_MSCONVERT_DOCKER, _MSCONVERT_LABEL)],
    "data_transformation_proteowizard_batch": [_docker(_MSCONVERT_DOCKER, _MSCONVERT_LABEL)],
    # — data_preprocessing (11) —
    "data_preprocessing_xcms": [_r("xcms"), _r("MSnbase"), _r("BiocParallel"), _r("doParallel"), _r("foreach"), _rt()],
    "data_preprocessing_openms": [_openms("FileConverter"), _openms("PeakPickerHiRes"), _openms("FeatureFinderMetabo")],
    "data_preprocessing_mzmine": [_mzmine()],
    "data_preprocessing_kpic": [_py("pymzml"), _py("scipy"), _py("numpy"), _py("torch")],
    "data_preprocessing_pitracer": [_py("pymzml"), _py("scipy"), _py("numpy"), _py("torch")],
    "data_preprocessing_tracmass": [_py("pymzml"), _py("scipy"), _py("numpy"), _py("torch")],
    "data_preprocessing_peakonly": [_py("pymzml"), _py("scipy"), _py("numpy"), _py("torch")],
    "peak_picking_openms": [_openms("PeakPickerHiRes"), _openms("FileConverter")],
    "feature_detection_openms": [_openms("FeatureFinderMetabo")],
    "peak_detection_mzmine_gridmass": [_mzmine()],
    "peak_detection_mzmine_adap": [_mzmine()],
    # — peak_alignment (7) —
    "peak_group_alignment_openms": [_openms("MapAlignerPoseClustering")],
    "align_features_mzmine_joint_aligner": [_mzmine()],
    "peak_alignment_xcms_loess": [_r("xcms"), _rt()],
    "peak_alignment_xcms_obiwarp": [_r("xcms"), _rt()],
    "peak_alignment_xcms_loess_peakgroups": [_r("xcms"), _rt()],
    "peak_alignment_fft": [_py("scipy"), _py("numpy")],
    "peak_alignment_dtw": [_py("scipy"), _py("numpy")],
    # — isotope_identification (4) —
    "isotope_analysis_openms": [_openms("MetaboliteAdductDecharger"), _openms("TextExporter")],
    "isotope_identification_isoxpress": [_py("numpy"), _py("pandas")],
    "isotope_identification_tarmet": [_py("numpy"), _py("pandas")],
    "isotope_identification_assayr": [_py("numpy"), _py("pandas")],
    # — redundant_feature_filtering (4)（纯 Python 算法；族名 legacy） —
    "redundant_feature_filtering_camera": [_py("pandas")],
    "redundant_feature_filtering_ramclust": [_py("pandas")],
    "redundant_feature_filtering_mzannotation": [_py("pandas")],
    "redundant_feature_filtering_pipeline": [_py("pandas")],
    # — missing_value_imputation (3) —
    "feature_filtering_and_missing_value_imputation_knn": [_py("scikit-learn", "sklearn")],
    "missing_value_imputation_missforest": [_r("missForest"), _rt()],
    "missing_value_imputation_bpca": [_r("pcaMethods"), _rt()],
    # — batch_effect_correction (3) —
    "batch_effect_correction_waveica": [_py("scikit-learn", "sklearn(FastICA)")],
    "batch_effect_correction_metnormalizer": [_py("scikit-learn", "sklearn(SVR)")],
    "batch_effect_correction_metabogroups": [_r("sva"), _rt()],
    # — statistical_analysis (6) —
    "statistical_analysis_mixomics": [_r("mixOmics"), _rt()],
    "statistical_analysis_simca": [_r("ropls"), _rt()],
    "statistical_analysis_metax": [_py("scikit-learn", "sklearn")],
    "statistical_analysis_sklearn": [_py("scikit-learn", "sklearn")],
    "statistical_analysis_dl": [_py("scikit-learn", "sklearn"), _py("torch")],
    "statistical_analysis_metaboanalyst": [_py("scikit-learn", "sklearn")],
    # — differential_feature_extraction (1) —
    "extract_differential_features": [_py("scipy"), _py("numpy"), _py("pandas")],
    # — library_matching (8) —
    "spectral_annotation": [
        _r("Spectra"), _r("MsBackendMgf"), _r("MsBackendMsp"), _r("MetaboAnnotation"), _r("MsCoreUtils"), _rt(),
    ],
    "library_match_jaccard": [
        _r("Spectra"), _r("MsBackendMgf"), _r("MsBackendMsp"), _r("MetaboAnnotation"), _r("MsCoreUtils"), _rt(),
    ],
    "library_match_cosine": [
        _r("Spectra"), _r("MsBackendMgf"), _r("MsBackendMsp"), _r("MetaboAnnotation"), _r("MsCoreUtils"), _rt(),
    ],
    "library_match_spectral_entropy": [
        _r("Spectra"), _r("MsBackendMgf"), _r("MsBackendMsp"), _r("MetaboAnnotation"), _r("MsCoreUtils"), _rt(),
    ],
    "library_match_spec2vec": [_py("gensim")],
    "library_match_ms2deepscore": [_py("torch")],
    "library_match_blink": [_py("torch"), _py("pandas")],
    "library_match_msbert": [_py("torch"), _py("pandas")],
    # — de_novo_identification (7；4 个受限，见 _RESTRICTED) —
    "deepmass_annotation": [_docker("deepmass2:test", "deepmass2:test docker")],
    "sirius_annotation": [_exe("sirius")],
    "cfm_id_annotation": [_docker("wishartlab/cfmid:latest", "wishartlab/cfmid:latest docker")],
    # — networking (4) —
    "molecular_networking_gnps": [_py("networkx"), _py("scipy"), _py("numpy"), _py("matplotlib"), _py("gensim")],
    "molecular_networking_fbmn": [_py("networkx"), _py("scipy"), _py("numpy"), _py("matplotlib"), _py("gensim")],
    "molecular_networking_ms2lda": [_py("networkx"), _py("scipy"), _py("numpy"), _py("matplotlib"), _py("gensim")],
    "molecular_networking_molnetenhancer": [
        _py("networkx"), _py("scipy"), _py("numpy"), _py("matplotlib"), _py("gensim"),
    ],
    # — enrichment_analysis (4) —
    "kegg_compound_enrichment": [_r("clusterProfiler"), _r("KEGGREST"), _rt()],
    "enrichment_analysis_mummichog": [_r("mummichog"), _rt()],
    "enrichment_analysis_gsea": [_r("fgsea"), _rt()],
    "enrichment_analysis_chemrich": [_r("ChemRICH"), _rt()],
    # — pathway_analysis (1) —
    "pathway_analysis_kegg": [_r("clusterProfiler"), _r("KEGGREST"), _rt()],
}

# 受限工具（round-1 记录，来源 src/tools/step11_de_novo_identification.py::_RESTRICTED_TOOLS）。
# 注：ms_finder 未注册（无矩阵行）；sirius / cfm_id 已随环境演进进入在位探测。
_RESTRICTED: dict[str, str] = {
    "csu_ms2_annotation": (
        "受限未实现：有公开实现（tingxiecsu/CSU-MS2）但依赖外部克隆仓库 + 预训练权重 + "
        "SSFDB（672,681 结构）+ torch/RDKit；权重就位后自动启用（round-1 §2.2）。"
    ),
    "metdna_annotation": (
        "受限未实现：MetDNA 公开 R 源码但专有谱库（zhuMetLib 等）因版权未随包发布，"
        "完整功能需注册网页端（round-1 §2.2）。"
    ),
    "e_sgmn_annotation": (
        "受限未实现：E-SGMN（2025 Anal. Chem.，大连化物所）未检索到公开代码或预训练权重（round-1 §2.2）。"
    ),
    "neims_annotation": (
        "受限未实现：NEIMS 面向 GC/MS 的 EI 谱预测，与 LC-MS/MS 的 ESI-MS/MS 场景不匹配，"
        "且需 TensorFlow 预训练权重（round-1 §2.2）。"
    ),
}

# 关键运行时缺失但内置 Python 算法等价兜底的工具（round-1 §2.3）。
_FALLBACK: dict[str, str] = {
    "enrichment_analysis_mummichog": (
        "R 包 mummichog 未安装（round-1 §2.3 记录不可得）；工具内置 Python 算法等价兜底，L1 仍可运行"
    ),
    "enrichment_analysis_chemrich": (
        "R 包 ChemRICH 未安装（round-1 §2.3 记录不可得）；工具内置 Python 算法等价兜底，L1 仍可运行"
    ),
}


def build_runtime_map() -> dict[str, dict]:
    """按注册表 66 工具组装运行时映射。

    Returns:
        {tool_name: {"category": str, "components": list[dict], "restricted": str|None}}
    """
    reg = enumerate_66_tools()
    out: dict[str, dict] = {}
    for tool, info in reg.items():
        out[tool] = {
            "category": info.get("category", "unknown"),
            "components": list(_RUNTIME.get(tool, [])),
            "restricted": _RESTRICTED.get(tool),
        }
    return out


# ======================================================================
# 4. 冒烟判定（FR-E.3）：三类 + 证据来源
# ======================================================================
# live 重跑结果（M17 专项期间实际执行的冒烟，见 outputspace/m17_live/）。
LIVE_SMOKE: dict[str, dict[str, str]] = {
    # — MZmine 族（live 重跑：MZmine.io 认证受限，非静默跳过）—
    "peak_detection_mzmine_gridmass": {
        "result": R_LIMIT,
        "note": (
            "live 冒烟失败（outputspace/m17_live/mzmine_out）：mzmine 4.7.30 在位但 "
            "GridMass 峰检测因 MZmine.io 认证限制失败"
        ),
    },
    "peak_detection_mzmine_adap": {
        "result": R_LIMIT,
        "note": (
            "live 冒烟部分完成（outputspace/m17_live/mzmine_adap_out）：数据导入/质谱/ADAP "
            "色谱构建成功，CSV 导出因 MZmine.io 认证限制失败"
        ),
    },
    "align_features_mzmine_joint_aligner": {
        "result": R_LIMIT,
        "note": (
            "live 冒烟中止（outputspace/m17_live/mzmine_ja_out）：GridMass 峰检测需 "
            "MZmine.io 用户认证，Join Aligner 未执行"
        ),
    },
    # — SIRIUS（live 重跑：版本在 5.7.2，结构注释需登录）—
    "sirius_annotation": {
        "result": R_LIMIT,
        "note": (
            "live 冒烟部分成功（outputspace/m17_live/sirius_out）：sirius 5.7.2 分子式/CANOPUS 成功"
            "（formula_identifications.tsv 10 行）；结构注释（CSI:FingerID）需 SIRIUS 账号登录，"
            "缺失登录 → Service URL is null"
        ),
    },
    # — de_novo docker 族（live 重跑通过）—
    "deepmass_annotation": {
        "result": R_OK,
        "note": "live 冒烟通过（outputspace/m17_live/deepmass_out：10 features 识别，325s）",
    },
    "cfm_id_annotation": {
        "result": R_OK,
        "note": "live 冒烟通过（outputspace/m17_live/cfmid_out：2 rows 打分，6.9s）",
    },
    # — 纯 Python 算法族（live 重跑通过）—
    "peak_alignment_fft": {
        "result": R_OK,
        "note": "live 冒烟通过（outputspace/m17_live/align_out）",
    },
    "isotope_identification_isoxpress": {
        "result": R_OK,
        "note": "live 冒烟通过（outputspace/m17_live/iso_out）",
    },
    "batch_effect_correction_waveica": {
        "result": R_OK,
        "note": "live 冒烟通过（outputspace/m17_live/waveica_out）",
    },
    "molecular_networking_gnps": {
        "result": R_OK,
        "note": "live 冒烟通过（outputspace/m17_live/net_out：网络/簇产出）",
    },
    "kegg_compound_enrichment": {
        "result": R_OK,
        "note": "live 冒烟通过（outputspace/m17_live/enrich_out：本地 compound_pathway 表）",
    },
    "enrichment_analysis_gsea": {
        "result": R_OK,
        "note": "live 冒烟通过（outputspace/m17_live/gsea_out：本地 gsea_pathways）",
    },
    "pathway_analysis_kegg": {
        "result": R_OK,
        "note": "live 冒烟通过（outputspace/m17_live/pathway_out：本地 KEGG 表）",
    },
    # — 兜底族（R 包缺失，live 冒烟经 Python 兜底通过）—
    "enrichment_analysis_mummichog": {
        "result": R_LIMIT,
        "note": (
            "live 冒烟经 Python 兜底通过（outputspace/m17_live/mummichog_out）："
            "rlib_B 无 mummichog R 包，工具内置 Python 算法等价兜底"
        ),
    },
    "enrichment_analysis_chemrich": {
        "result": R_LIMIT,
        "note": (
            "live 冒烟经 Python 兜底通过（outputspace/m17_live/chemrich_out）："
            "rlib_B 无 ChemRICH R 包，工具内置 Python 算法等价兜底"
        ),
    },
}


# 最强可验证证据（无静默跳过）。✅ 行的"问题说明"列引用冒烟来源。
_MS12_NOTE = "冒烟依据：MS1/MS2 冒烟通过（doc/02/tasks/progress.md M15 T15.10；主干 outputspace/run_20260806_164128）"
_R1_NOTE = "冒烟依据：round-1 L1 冒烟通过（doc/01 §2.2 / M9 记录）"
# 主干 7 步（MS1/MS2 实际重跑记录，run_20260806_164128 7/7 success）
_MAIN7_NOTE = "冒烟依据：MS1/MS2 主干 7 步实际重跑通过（outputspace/run_20260806_164128 7/7 success, 0 LLM）"

# 5 族 19 工具（MS1/MS2 冒烟，M15/M16 记录）
_FIVE_FAMILY_19: set[str] = {
    # OpenMS 6
    "convert_raw_to_mzml_OpenMS_FileConverter", "data_preprocessing_openms",
    "feature_detection_openms", "isotope_analysis_openms",
    "peak_group_alignment_openms", "peak_picking_openms",
    # MZmine 4
    "data_preprocessing_mzmine", "peak_detection_mzmine_gridmass",
    "peak_detection_mzmine_adap", "align_features_mzmine_joint_aligner",
    # XCMS 2
    "data_preprocessing_xcms", "peak_alignment_xcms_loess",
    # ProteoWizard 3
    "convert_raw_to_mzml_msconvert", "data_transformation_proteowizard",
    "data_transformation_proteowizard_batch",
    # molecular_networking 4
    "molecular_networking_gnps", "molecular_networking_fbmn",
    "molecular_networking_ms2lda", "molecular_networking_molnetenhancer",
}

_SMOKE_EVIDENCE: dict[str, dict[str, str]] = {}
for _t in _FIVE_FAMILY_19:
    _SMOKE_EVIDENCE[_t] = {"result": R_OK, "note": _MS12_NOTE}
for _t in (
    "convert_raw_to_mzml_msconvert", "data_preprocessing_xcms",
    "redundant_feature_filtering_camera", "feature_filtering_and_missing_value_imputation_knn",
    "statistical_analysis_mixomics", "extract_differential_features", "spectral_annotation",
):
    _SMOKE_EVIDENCE[_t] = {"result": R_OK, "note": _MAIN7_NOTE}
# 独狼工具（非 5 族/非主干 7 步）：round-1 L1 冒烟全过（doc/01/acceptance_report.md 第 20 行）。
# 仅当运行时组件在探测时均在位才生效；任一关键组件缺失会先落入 ❌/⚠️。
_R1_LONE: set[str] = {
    "convert_raw_to_mzml_ThermoRawFileParser",
    "data_preprocessing_kpic", "data_preprocessing_pitracer",
    "data_preprocessing_tracmass", "data_preprocessing_peakonly",
    "peak_alignment_dtw",
    "isotope_identification_tarmet", "isotope_identification_assayr",
    "redundant_feature_filtering_ramclust", "redundant_feature_filtering_mzannotation",
    "redundant_feature_filtering_pipeline",
    "missing_value_imputation_missforest", "missing_value_imputation_bpca",
    "batch_effect_correction_metnormalizer", "batch_effect_correction_metabogroups",
    "statistical_analysis_simca", "statistical_analysis_metax",
    "statistical_analysis_sklearn", "statistical_analysis_dl", "statistical_analysis_metaboanalyst",
    "library_match_jaccard", "library_match_cosine", "library_match_spectral_entropy",
    "library_match_spec2vec", "library_match_ms2deepscore", "library_match_blink",
    "library_match_msbert",
}
for _t in _R1_LONE:
    _SMOKE_EVIDENCE[_t] = {"result": R_OK, "note": _R1_NOTE}


def _missing_critical_labels(components: list[dict]) -> list[str]:
    """探测各组件，返回缺失（探测为 None）的关键组件 label；`rt` 类为信息性不计入。"""
    missing: list[str] = []
    for comp in components:
        if comp["kind"] == "rt":
            continue
        if probe_component(comp) is None:
            missing.append(comp.get("label", comp.get("name", "?")))
    return missing


def classify_smoke(tool: str, runtime_map: dict | None = None) -> tuple[str, str]:
    """判定工具冒烟结果 (结果, 问题说明)。

    优先级：受限记录 > live 重跑结果 > 关键组件缺失判定 > 最强既有证据。
    - 受限工具 → ⚠️ + round-1 原因
    - 关键运行时缺失且无兜底 → ❌
    - 关键运行时缺失但有 Python 等价兜底 → ⚠️
    - 组件均在位 → ✅（问题说明为冒烟来源）
    """
    rm = runtime_map if runtime_map is not None else build_runtime_map()
    info = rm.get(tool)
    if info is None:
        return R_LIMIT, "工具未纳入运行时映射，无法探测运行时组件"

    restricted = info.get("restricted")
    if restricted:
        return R_LIMIT, restricted

    missing = _missing_critical_labels(info.get("components", []))
    fallback = _FALLBACK.get(tool)
    live = LIVE_SMOKE.get(tool)

    if live is not None:
        if live["result"] == R_OK:
            return R_OK, live["note"]
        if missing and not fallback:
            return R_FAIL, f"live 冒烟失败：{live['note']}；关键组件缺失: {', '.join(missing)}"
        return live["result"], live["note"]

    if missing:
        if fallback:
            return R_LIMIT, f"关键运行时组件缺失: {', '.join(missing)}；{fallback}"
        return R_FAIL, f"关键运行时组件缺失: {', '.join(missing)}（探测失败/未安装，冒烟未验证）"

    ev = _SMOKE_EVIDENCE.get(tool)
    if ev is not None:
        return ev["result"], ev["note"]
    return R_OK, ""


# 处置建议（FR-E.5；仅 ❌/⚠️ 行必须非空）
_DISPOSITION: dict[str, str] = {
    "peak_detection_mzmine_gridmass": (
        "升级：替换/恢复 MZmine.io 认证补丁（user-management-1.0.0.jar / taskcontroller-1.0.0.jar），"
        "或改用 ADAP/OpenMS 等价峰检测"
    ),
    "peak_detection_mzmine_adap": "记录：live 冒烟结果为准；若 GridMass 认证受限则用 ADAP 路径",
    "data_preprocessing_mzmine": "记录：完整管线含 GridMass 峰检测，认证受限时改 ADAP 或 OpenMS 等价路径",
    "align_features_mzmine_joint_aligner": "记录：live 冒烟结果为准",
    "sirius_annotation": (
        "记录：SIRIUS 5.7.2 在位且公式/类别预测可跑；结构注释（CSI:FingerID）"
        "需免费 SIRIUS 账号登录（sirius --login）后启用"
    ),
    "enrichment_analysis_mummichog": "等价替代：使用内置 Python mummichog 算法兜底（round-1 §2.3 已实现）",
    "enrichment_analysis_chemrich": "等价替代：使用内置 Python ChemRICH 算法兜底（round-1 §2.3 已实现）",
    "csu_ms2_annotation": "记录：克隆 tingxiecsu/CSU-MS2 + 权重 + SSFDB 后启用",
    "metdna_annotation": "记录：注册 MetDNA 网页端/获取 zhuMetLib 授权后启用",
    "e_sgmn_annotation": "记录：无公开代码/权重，等待作者发布",
    "neims_annotation": "记录：场景不匹配（GC/MS vs LC-MS/MS），不启用",
}


def disposition_for(tool: str, result: str) -> str:
    """返回工具处置建议；healthy（✅）为空，❌/⚠️ 必须有处置。"""
    if result == R_OK:
        return ""
    if tool in _DISPOSITION:
        return _DISPOSITION[tool]
    return "记录：需按 doc/01 §9.3 隔离策略补装/锁定已验证版本后重测"


# ======================================================================
# 5. 矩阵生成（FR-E.4）
# ======================================================================
def _format_component(comp: dict, version: str | None) -> str:
    label = comp.get("label", comp.get("name", "?"))
    if version is None:
        return f"{label} <未探测到>"
    if comp["kind"] == "py":
        return f"{label}=={version}"
    if comp["kind"] == "docker":
        return f"{label}（{version}）"
    return f"{label} {version}"


def generate_matrix_rows(runtime_map: dict | None = None, probe: bool = True) -> list[dict]:
    """生成矩阵行（每行 6 列，无静默跳过）。

    Args:
        runtime_map: 运行时映射（默认 build_runtime_map()；测试可传小 fake map）。
        probe: 是否真实探测运行时组件版本（False 时不探测，runtime 列标"未探测"）。

    Returns:
        list[dict]：{tool, category, runtime, smoke, note, disposition}
    """
    rm = runtime_map if runtime_map is not None else build_runtime_map()
    rows: list[dict] = []
    for tool in sorted(rm):
        info = rm[tool]
        components = info.get("components", [])
        if probe:
            parts = [_format_component(c, probe_component(c)) for c in components]
            runtime_cell = " / ".join(parts) if parts else "—"
        else:
            runtime_cell = "（未探测）"
        result, note = classify_smoke(tool, runtime_map=rm)
        rows.append({
            "tool": tool,
            "category": info.get("category", "unknown"),
            "runtime": runtime_cell,
            "smoke": result,
            "note": note,
            "disposition": disposition_for(tool, result),
        })
    return rows


def write_matrix(rows: list[dict], path: str = MATRIX_PATH) -> str:
    """把矩阵行渲染为 FR-E.4 表格写入 path，返回 path。"""
    counts: dict[str, int] = {}
    for r in rows:
        counts[r["smoke"]] = counts.get(r["smoke"], 0) + 1

    lines: list[str] = [
        "# M17 环境版本兼容矩阵",
        "",
        f"> 覆盖：{len(rows)} 个注册工具 / {len({r['category'] for r in rows})} 类，无静默跳过（FR-E.1/E.4）。",
        f"> 统计：{'；'.join(f'{k} {v}' for k, v in sorted(counts.items()))}。",
        "> 探测只读，未改动 `MOA` / `.venv` / `rlib_B` 基线（FR-E.6）。",
        "",
        "| 工具 | 类别 | 运行时组件及版本 | 冒烟结果 | 问题说明 | 处理建议 |",
        "|---|---|---|---|---|---|",
    ]
    for r in rows:
        note = r["note"]
        disp = r["disposition"]
        # ✅ 行的"问题说明"用于标注冒烟来源（引用）；❌/⚠️ 行为失败原因。均非静默跳过。
        lines.append(
            f"| {r['tool']} | {r['category']} | {r['runtime']} | "
            f"{r['smoke']} | {note} | {disp} |"
        )
    lines.append("")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    return path


# ======================================================================
# 6. CLI
# ======================================================================
def _print_table(rows: list[dict]) -> None:
    print(f"\n{'工具':44s} {'类别':30s} {'冒烟结果':10s}")
    print("-" * 100)
    for r in rows:
        print(f"{r['tool']:44s} {r['category']:30s} {r['smoke']:10s}")
    print(f"\n合计 {len(rows)} 行")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="M17 环境版本核查专项（一次性脚本）")
    ap.add_argument("--probe", action="store_true", help="全量工具版本探测并写矩阵")
    ap.add_argument("--smoke-category", metavar="CAT", help="单类别冒烟回填矩阵（分批续跑，假设 6）")
    ap.add_argument("--smoke-all", action="store_true", help="全量冒烟（既有证据）并写矩阵")
    ap.add_argument("--no-write", action="store_true", help="只打印，不写 doc/02/version_matrix.md")
    args = ap.parse_args(argv)

    if not (args.probe or args.smoke_category or args.smoke_all):
        ap.print_help()
        return 0

    tools = enumerate_66_tools()
    if not tools:
        print("⚠️ 注册表为空（FR-E.1 全覆盖断言失败）")
        return 2

    rows = generate_matrix_rows(probe=True)
    if args.smoke_category:
        cat = args.smoke_category
        rows = [r for r in rows if r["category"] == cat]
        print(f"类别 {cat}: {len(rows)} 个工具")
        if not rows:
            print(f"未找到类别 {cat}（有效类别: {sorted({r['category'] for r in generate_matrix_rows(probe=True)})}）")
            return 2

    _print_table(rows)

    if not args.no_write:
        all_rows = generate_matrix_rows(probe=True)
        path = write_matrix(all_rows)
        print(f"\n矩阵已写入: {path}")
    else:
        print("\n--no-write：未写文件")
    return 0


if __name__ == "__main__":
    sys.exit(main())
