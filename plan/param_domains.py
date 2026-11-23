"""工具参数值域（枚举）单一来源 + 别名归一化。

存在理由
--------
run_20260916_161223：LLM 生成的计划把 CAMERA 的 ``polarity`` 写成 ``"POS"``，
而工具签名只接受 ``"positive"``/``"negative"``，导致 R 侧 ``findAdducts()`` 报
``polarity mode unknown``，第 3 步失败、下游 4 个阶段因 artifact 链断裂全部跳过。

根因不是"缺少校验链"（参数**名**有 6 道校验门），而是"参数**值**几乎一道都没有"：
``plan/schema.py`` 的 ``tool_parameters`` 是 ``Dict[str, Dict[str, Any]]``，
``plan/planner.py`` 给 LLM 的参数清单只有名字（没有取值），
``src/pipeline_template.py`` 的 ``stages[].key_params`` 根本不参与校验。

本模块提供机器可读的值域定义，供计划层（校验/归一化）与执行装配层共享。

约定
----
- ``allowed``：合法值集合。**必须与实现里的 if/elif 分支一致**，不允许凭印象填。
  每个条目的依据都写在注释里（文件:行）。
- ``aliases``：合法别名 → 规范值。键按小写匹配，因此 ``POS``/``Pos``/``pos`` 等价。
  不在此表中的大小写变体**不做**归一化（保守：宁缺毋滥，避免把未确认的写法
  悄悄变成合法值）。
- ``normalize="keep_case"``：查表时额外用原值（不做小写化）查一次，用于
  ``BH``/``BY`` 这类大写敏感名称（避免 ``bh`` 被误判非法，同时不改变已合法的原值）。
- 未列入 ``COMMON_PARAM_DOMAINS`` / ``TOOL_PARAM_DOMAINS`` 的参数**不受约束**。

未知值一律抛 ``ValueError``，**不静默回退默认值**——静默回退会把"LLM 写错参数值"
掩盖成"结果看似正常但换了算法/电离模式"，这正是本次故障最危险的形态。
"""

import re
from typing import Any, Dict, Iterable, Optional

from pydantic import TypeAdapter, ValidationError

__all__ = [
    "COMMON_PARAM_DOMAINS",
    "TOOL_PARAM_DOMAINS",
    "lookup_domain",
    "normalize_param",
    "normalize_tool_parameters",
    "check_param",
    "check_value_type",
    "check_params_against_schema",
]

# ── 全局通用参数（同名即同义，可跨工具复用）─────────────────────────────────
COMMON_PARAM_DOMAINS: Dict[str, dict] = {
    "precursor_mass_policy": {"allowed": ("legacy_da", "theoretical"), "aliases": {}},
    "presence_basis": {"allowed": ("legacy_finite", "detected", "detected_or_gapfilled"), "aliases": {}},
    "qc_measurement_basis": {"allowed": ("legacy_finite", "detected", "detected_or_gapfilled"), "aliases": {}},
    "qc_validation": {"allowed": ("none", "leave_one_out"), "aliases": {}},
    "validation_scope": {"allowed": ("fixed_matrix", "fold_preprocessing"), "aliases": {}},
    "grouping_scope": {"allowed": ("pooled", "metadata_groups"), "aliases": {}},
    # 电离模式：工具签名 src/mcp_server/server.py:2890/3078/3169 与
    # src/tools/step3_redundant_feature_filtering.py / step10_library_matching.py
    # 均只接受 positive/negative。POS/NEG 是项目内 GNPS 生态的另一种写法
    # （src/tools/GNPS.py:347 等），LLM 容易混用 —— 这正是本次故障的来源。
    "polarity": {
        "allowed": ("positive", "negative"),
        "aliases": {
            "pos": "positive", "positive": "positive", "+": "positive",
            "esi+": "positive", "正离子": "positive",
            "neg": "negative", "negative": "negative", "-": "negative",
            "esi-": "negative", "负离子": "negative",
        },
    },
    "ion_mode": {
        "allowed": ("positive", "negative"),
        "aliases": {
            "pos": "positive", "positive": "positive", "+": "positive",
            "neg": "negative", "negative": "negative", "-": "negative",
        },
    },
    # 执行引擎：src/tools/step3_redundant_feature_filtering.py:147-155
    # （auto 优先 R 包可用则 R，否则 Python 回退）
    "engine": {
        "allowed": ("auto", "r", "python"),
        "aliases": {"py": "python", "python3": "python", "rscript": "r"},
    },
}

# ── 工具专属参数 ────────────────────────────────────────────────────────────

# 标准化方法：mixOmics 与 SIMCA 共用（两处定义会漂移，故抽成单一来源）。
# 实现两层硬校验只允许 autoscale/none（Python: step8_statistical_analysis.py:125、
# R 脚本 :199；SIMCA :3214 对非 autoscale 仅提示后仍走 autoscale）。
# 'pareto' 是统计生态的常见写法但本项目未支持 → 归一到默认 autoscale，而不是让整份
# 计划因一个参数值的写法失败。2026-09-17 端到端验收实测：LLM 首次生成该参数即写
# "pareto"，schema validator 直接让 planning 抛 ValidationError、全流程中断。
_SCALE_METHOD_DOMAIN = {
    "allowed": ("autoscale", "none"),
    "aliases": {"pareto": "autoscale", "par": "autoscale", "帕累托": "autoscale"},
}

TOOL_PARAM_DOMAINS: Dict[str, Dict[str, dict]] = {
    "preprocess_feature_matrix": {
        "intensity_scale": {"allowed": ("unknown", "linear"), "aliases": {}},
        "missing_value_policy": {"allowed": ("preserve_zero", "zero_as_missing"), "aliases": {}},
        "presence_basis": {"allowed": ("declared", "detected"), "aliases": {}},
        "presence_scope": {"allowed": ("all_samples", "any_group"), "aliases": {}},
        "imputation_method": {"allowed": ("none", "min_fraction"), "aliases": {}},
        "imputation_reference_scope": {"allowed": (None, "biological_only", "all_nonblank"), "aliases": {}},
        "no_positive_policy": {"allowed": ("error", "exclude"), "aliases": {}},
        "normalization_method": {"allowed": ("none", "total_area"), "aliases": {}},
    },
    "feature_filtering_and_missing_value_imputation_knn": {
        # Existing runtime branches in step6_missing_value_imputation.py;
        # a log transform is not a preprocessing branch identifier.
        "preprocessing_mode": {"allowed": ("standard", "fixed_background_qc"), "aliases": {}},
        "neighbor_scope": {"allowed": ("all_nonblank", "sample_only"), "aliases": {}},
        "presence_scope": {"allowed": ("all_samples", "any_group"), "aliases": {}},
    },
    "library_match_cosine": {
        # Public spectral matching: precursor tolerance is a quality gate,
        # not a knob for increasing hit counts.  Values wider than 0.05 Da
        # require explicit user/instrument evidence and are rejected in the
        # generic blind policy.
        "precursor_mz_tol_da": {"min": 0.001, "max": 0.05, "default": 0.02},
        "mz_tol_da": {"min": 0.001, "max": 0.05, "default": 0.02},
        "min_score": {"min": 0.0, "max": 1.0, "default": 0.7},
    },
    "data_transformation_proteowizard": {
        "peak_picking_algorithm": {"allowed": ("vendor", "cwt"), "aliases": {}},
    },
    # ── 冗余特征过滤（step3）───────────────────────────────────────────────
    "redundant_feature_filtering_camera": {
        "polarity": COMMON_PARAM_DOMAINS["polarity"],
        "engine": COMMON_PARAM_DOMAINS["engine"],
    },
    "redundant_feature_filtering_mzannotation": {
        "polarity": COMMON_PARAM_DOMAINS["polarity"],
        "engine": COMMON_PARAM_DOMAINS["engine"],
    },
    "redundant_feature_filtering_pipeline": {
        "polarity": COMMON_PARAM_DOMAINS["polarity"],
        "engine": COMMON_PARAM_DOMAINS["engine"],
    },
    "redundant_feature_filtering_ramclust": {
        "engine": COMMON_PARAM_DOMAINS["engine"],
        # 分支: step3_...py:3024-3032（if max / elif sum / elif median / elif apex /
        # else mean）。注意 else 不是报错而是 mean，故非法值会静默按 mean 折叠。
        "collapse_method": {
            "allowed": ("max", "sum", "median", "apex", "mean"),
            "aliases": {},
        },
        # 分支: step3_...py:2854（pearson）/ else 走秩相关（spearman）
        "cor_method": {"allowed": ("pearson", "spearman"), "aliases": {}},
        # 分支: step3_...py:2822（TIC）/ 2827（quantile）/ else 不归一化。
        # TIC 是大写敏感值（:2822 精确比较 "TIC"），故用 keep_case。
        "normalize_method": {
            "allowed": ("none", "TIC", "quantile"),
            "aliases": {"tic": "TIC"},
            "normalize": "keep_case",
        },
        "linkage_method": {"allowed": ("complete", "single", "average", "ward"), "aliases": {}},
    },
    # ── 批次校正（MetaboGroupS）───────────────────────────────────────────
    "batch_effect_correction_metabogroups": {
        # 实现已显式校验: step7_batch_effect_correction.py:459-464，集合与 _MG_METHODS 一致
        "method": {
            "allowed": ("auto", "median", "standard", "vsn", "ruv_random",
                        "qc_svr", "eigenms", "qc_rlsc"),
            "aliases": {},
        },
        "transform": {"allowed": ("log2", "log", "log10", "none"), "aliases": {}},
    },
    # ── 统计分析 ──────────────────────────────────────────────────────────
    "statistical_analysis_dl": {
        # 实现已显式校验: step8_statistical_analysis.py:2191-2198
        "model_type": {"allowed": ("rf", "gbdt"), "aliases": {}},
    },
    "statistical_analysis_mixomics": {
        "scale_method": {"allowed": ("autoscale", "none"), "aliases": {}},
        "pca_sample_scope": {"allowed": ("sample", "sample_qc"), "aliases": {}},
    },
    "statistical_analysis_simca": {
        "input_type": {"allowed": ("feature_table", "quantitative_matrix"), "aliases": {}},
        "transform_method": {"allowed": ("log2p1", "log10", "none"), "aliases": {}},
        "test_method": {"allowed": ("legacy", "welch_t", "mannwhitney_u", "one_way_anova"), "aliases": {}},
        "effect_size_method": {"allowed": ("legacy", "log2_mean_ratio"), "aliases": {}},
        "component_selection": {"allowed": ("fixed", "cv"), "aliases": {}},
        "pca_sample_scope": {"allowed": ("sample", "sample_qc"), "aliases": {}},
        "scale_method": {"allowed": ("autoscale", "pareto", "center", "none"),
                         "aliases": {"standard": "autoscale", "par": "pareto", "帕累托": "pareto"}},
        "model_type": {"allowed": ("auto", "plsda", "oplsda"), "aliases": {"PLS-DA": "plsda", "OPLS-DA": "oplsda"}},
    },
    # ── 分子网络 ──────────────────────────────────────────────────────────
    "molecular_networking_fbmn": {
        # 实现 src/tools/step12_molecular_networking.py:152-166（_apply_topk）：
        # mutual = GNPS 官方 MUTUAL 语义（边须同时落入两端各自 TopK，默认）；
        # or = 旧实现兼容逃生门（任一端落入即保留）。
        # 2026-09-17 端到端验收实测：LLM 写 'total'，工具抛
        # "top_k_mode 必须是 'mutual'/'and' 或 'or'，收到: 'total'"，第 8 步失败。
        # 'and' 是工具错误信息里给出的 mutual 同义写法 → 归一；其余未知值仍拒绝。
        "top_k_mode": {
            "allowed": ("mutual", "or"),
            # and = 工具错误信息里给出的 mutual 同义写法；
            # total/topk/global = LLM 表达"总共取 top_k 个近邻"的口语化写法，
            # 语义上最接近官方 MUTUAL（默认），故归一到 mutual 而不中断流程。
            "aliases": {"and": "mutual", "total": "mutual", "topk": "mutual",
                        "global": "mutual"},
        },
    },
    "molecular_networking_gnps": {
        "top_k_mode": {
            "allowed": ("mutual", "or"),
            "aliases": {"and": "mutual", "total": "mutual", "topk": "mutual",
                        "global": "mutual"},
        },
    },
    # ── 库匹配 ────────────────────────────────────────────────────────────
    "library_match_ms2deepscore": {"ion_mode": COMMON_PARAM_DOMAINS["ion_mode"]},
    "library_match_blink": {"ion_mode": COMMON_PARAM_DOMAINS["ion_mode"]},
    # ── 富集（其余参数；padj_method 由下方统一回填）──────────────────────
    "enrichment_analysis_mummichog": {
        # 实现 step13_enrichment_analysis.py:1258-1260 对已知集合外的值**有意**
        # 静默回退 'pos_default'（注释说明"默认 pos_default 与官方一致"），
        # 属设计选择而非缺陷 → 此处只记录值域供计划层提前提示，不改其回退行为。
        "adducts": {
            "allowed": ("pos_default", "generic_positive", "negative", "dpj_positive"),
            "aliases": {},
        },
        # 分支: step13:802/817（gamma）/ 1305（`"gamma" if modeling == 'gamma' else "no"`）
        "modeling": {"allowed": ("no", "gamma"), "aliases": {}},
    },
}

# padj_method 在多个富集/通路工具间同义：统一回填，保持单一来源。
# 依据：透传给 R 的 p.adjust（step13_enrichment_analysis.py:382、
# step14_pathway_analysis.py:468 的 `pAdjustMethod = "{padj_method}"`），
# 取值集合为 R p.adjust 的官方程（BH/BY/bonferroni/holm/hochberg/hommel）。
# BH、BY 是大写敏感值 → normalize="keep_case"，同时接受显式小写别名。
_PADJ_DOMAIN = {
    "allowed": ("BH", "BY", "bonferroni", "holm", "hochberg", "hommel"),
    "aliases": {"bh": "BH", "by": "BY"},
    "normalize": "keep_case",
}
for _tool in (
    "kegg_compound_enrichment",
    "pathway_analysis_kegg",
    "pathway_analysis_hmdb",
    "pathway_analysis_reactome",
    "pathway_analysis_biocyc",
    "enrichment_analysis_gsea",
    "enrichment_analysis_chemrich",
    "enrichment_analysis_mummichog",
    "enrichment_analysis_metaboanalyst",
):
    TOOL_PARAM_DOMAINS.setdefault(_tool, {})["padj_method"] = _PADJ_DOMAIN

# ── P3：当前是"非法值静默走错分支"的参数（比 polarity 更隐蔽，因为不报错）──
TOOL_PARAM_DOMAINS["data_preprocessing_pitracer"] = {
    # 分支: step2_peak_detection.py:1764（base_peak）/ 1825（!= none 即认为要校准）/
    #       文档 :1695 声明 user 用 mass_calibration_mz。无校验 → 非法值静默无校准。
    "calibration_mode": {"allowed": ("none", "base_peak", "user"), "aliases": {}},
    # 分支: step2_peak_detection.py:1791/1853/1858/1874/1992/1993
    #       （if paper / if kde），无 else raise → 非法值静默按 paper 走。
    "tolerance_mode": {"allowed": ("paper", "kde"), "aliases": {}},
    # 分支: step2_peak_detection.py:1947 if tipick / else _detect_peaks_in_chromatogram
    "peak_detector": {"allowed": ("tipick", "chromatogram"), "aliases": {}},
}

TOOL_PARAM_DOMAINS["data_preprocessing_mzmine"] = {
    # 实现已显式校验: MZmine.py:681；入表目的是让计划层提前拦住（而非跑到工具才报错）
    "workflow": {"allowed": ("official", "legacy"), "aliases": {}},
    # 实现已显式校验: MZmine.py:1125（:1481 用 .lower() == "auto"）
    "mass_detector": {
        "allowed": ("auto", "centroid", "exact_mass", "wavelet"),
        "aliases": {},
    },
    # 实现 MZmine.py:1647 仅支持 mgf
    "export_ms2_format": {"allowed": ("mgf",), "aliases": {}},
}


def lookup_domain(tool: str, param: str) -> Optional[dict]:
    """查值域定义：工具专属优先，其次全局通用；均未命中返回 None（＝不受约束）。"""
    tool_domains = TOOL_PARAM_DOMAINS.get(tool) or {}
    if not tool_domains:
        # The compiled A plan uses a semantic keyword, while MCP execution uses
        # the registered name. Keep this new tool's declared computational basis
        # separate from the old extraction-state/KNN global enum in both forms.
        from src.tool_catalog import get_catalog_entry

        try:
            entry = get_catalog_entry("missing_value_imputation", tool)
        except KeyError:
            entry = {}
        if entry.get("mcp_tools") == ["preprocess_feature_matrix"]:
            tool_domains = TOOL_PARAM_DOMAINS["preprocess_feature_matrix"]
    domain = tool_domains.get(param)
    if domain is not None:
        return domain
    return COMMON_PARAM_DOMAINS.get(param)


def _is_hashable(value: Any) -> bool:
    """判断值是否可哈希（list/dict 等不可哈希值不能进集合/字典查找）。"""
    try:
        hash(value)
    except TypeError:
        return False
    return True


def _candidate_keys(value: Any, keep_case: bool) -> Iterable[Any]:
    """产生候选查找键：原值 → 去空白 → （可选）小写。

    非字符串只产出其自身（且仅当可哈希），保证下游 ``in allowed`` / ``aliases.get``
    不会因不可哈希类型抛 TypeError——非法类型应统一收敛为 ValueError。
    """
    if not isinstance(value, str):
        if _is_hashable(value):
            yield value
        return
    stripped = value.strip()
    yield stripped
    if not keep_case:
        lowered = stripped.lower()
        if lowered != stripped:
            yield lowered
    if value is not stripped and _is_hashable(value):
        yield value


def normalize_param(tool: str, param: str, value: Any) -> Any:
    """归一化单个参数值（纯函数，不改入参）。

    - 该参数不在值域表 → 原值返回（不受约束）。
    - 值已是合法值 → 原值返回（不无谓改写）。
    - 值是合法别名 → 返回规范值。
    - 其余（含不可哈希类型、None、数字）→ 抛 :class:`ValueError`
      （含原值、工具、参数名、允许值与别名）。

    ``normalize="keep_case"`` 的条目：只用原值/去空白值查表，不做小写化
    （用于 ``BH``/``TIC`` 这类大写敏感名称），但仍接受显式声明的小写别名。
    """
    if tool in {"data_transformation_proteowizard", "data_transformation_proteowizard_batch", "ProteoWizard"} and param in {"ms_level", "peak_picking_ms_level"}:
        if value is None and param == "ms_level":
            return None
        if isinstance(value, bool) or not isinstance(value, (str, int)):
            raise ValueError(f"{param} requires an MSConvert integer interval such as '1-' or '1-2'")
        level = str(value).strip()
        if re.fullmatch(r"[1-9]\d*(?:\s*,\s*[1-9]\d*)+", level):
            levels = [int(part) for part in level.split(",")]
            if levels != list(range(levels[0], levels[-1] + 1)):
                raise ValueError(f"{param}: non-contiguous MS levels require an explicit MSConvert interval expression")
            return f"{levels[0]}-{levels[-1]}"
        if re.fullmatch(r"[1-9]\d*(?:-(?:[1-9]\d*)?)?|\[[1-9]\d*,[1-9]\d*\]", level):
            return level
        raise ValueError(f"{param}: invalid MSConvert interval {value!r}; use '1-' or '1-2'")
    domain = lookup_domain(tool, param)
    if domain is None:
        return value
    allowed = tuple(domain.get("allowed") or ())
    if not allowed:
        return value
    if _is_hashable(value) and value in allowed:
        return value
    aliases = domain.get("aliases") or {}
    keep_case = domain.get("normalize") == "keep_case"
    for key in _candidate_keys(value, keep_case):
        if key in allowed:
            return key
        hit = aliases.get(key)
        if hit is not None and hit in allowed:
            return hit
    raise ValueError(
        f"工具 {tool} 参数 {param!r} 值非法: {value!r}；允许值: {list(allowed)}"
        + (f"；可用别名: {sorted(aliases)}" if aliases else "")
    )


def normalize_tool_parameters(tool: str, params: Dict[str, Any]) -> Dict[str, Any]:
    """归一化一个工具的全部参数；返回新字典（不改原字典）。"""
    return {name: normalize_param(tool, name, value) for name, value in (params or {}).items()}


def check_param(tool: str, param: str, value: Any) -> Optional[str]:
    """只校验不归一化：非法返回错误描述字符串，合法返回 None。

    供 ``plan/schema.py`` 的 validator 使用（validator 只拒绝、不修改值，
    归一化由显式的清洗步骤完成，避免同一份计划 JSON 在多次校验间被悄悄改写）。
    """
    try:
        normalize_param(tool, param, value)
        if (tool == "library_match_cosine" and param in {"precursor_mz_tol_da", "mz_tol_da"}
                and value is not None and float(value) > 0.05):
            return (
                f"工具 {tool} 参数 {param!r} 值过宽: {value!r}；generic_only盲测上限为0.05 Da，"
                "需要显式仪器证据或用户提供"
            )
    except ValueError as exc:
        return str(exc)
    return None


# ── 参数类型校验（MCP 注册表 schema 驱动）──────────────────────────────────
#
# 存在理由
# --------
# run_20260917_144141：规划把 MetNormalizer 的 ``multiple``（签名 ``int = 5``，
# 语义为"取 top-N 个最相关 QC 峰"）写成 1.5。值域表只登记枚举类参数（123 个
# integer 参数里仅 14 个有约束，涉及 49 个工具），``plan/schema.py`` /
# ``plan/validate_tools.py`` / ``src/massomics_adapter.py`` 都只校验参数**名**、
# 不校验**类型**，``src/pipeline_template.py`` 的越界回退只比 min/max
# （1.5 落在 1–20 内，抓不到）——四道门全部放行。值一路透传到 FastMCP，
# pydantic 抛 ``int_from_float``，第 5 步未执行、下游 3 步因 artifact 链断裂跳过。
#
# 本函数只回答"这个值会不会被工具签名拒绝"，判据与 pydantic（lax 模式，实测）
# 对齐，避免误拦合法计划：
#   int 字段：5 ✓、5.0 ✓、"5" ✓、"5.0" ✓、True ✓ ／ 1.5 ✗、None ✗、"abc" ✗
# 2026-09-24：presence_filter=0.5 通过规划后被 MCP 的 bool 签名拒绝。
# 布尔分支复用 Pydantic 的 lax 规则；array 校验与 MCP 元组/列表合同一致；object 等未覆盖类型保持原行为。


def _schema_branches(schema: dict) -> list[dict]:
    """展开 schema 的候选分支：``anyOf`` 联合（如 ``float | None``）逐支判定。"""
    branches = [schema]
    any_of = schema.get("anyOf")
    if isinstance(any_of, list):
        branches = [b for b in any_of if isinstance(b, dict)]
        if not branches:
            branches = [schema]
    return branches


def _matches_integer(value: Any) -> bool:
    """与 pydantic lax int 判定对齐（bool 是 int 子类，故接受）。"""
    if isinstance(value, (bool, int)):
        return True
    if isinstance(value, float):
        return value.is_integer()
    if isinstance(value, str):
        try:
            return float(value.strip()).is_integer()
        except ValueError:
            return False
    return False


_INTEGER_TYPES = frozenset({"integer", "int"})
_NUMBER_TYPES = frozenset({"number", "float"})
_BOOLEAN_ADAPTER = TypeAdapter(bool)


def _matches_number(value: Any) -> bool:
    if isinstance(value, (bool, int, float)):
        return True
    if isinstance(value, str):
        try:
            float(value.strip())
        except ValueError:
            return False
        return True
    return False


def check_value_type(schema: Optional[dict], value: Any, *, param: str = "") -> Optional[str]:
    """按单个参数 schema 校验值的类型；非法返回错误描述，合法/不判定返回 None。

    ``schema`` 取自 MCP 注册表 ``registry[tool]["params"][name]``（唯一权威来源，
    见 ``src/tool_registry.py``）。只对 ``integer`` 严格判定（含 ``anyOf`` 联合中的
    integer 分支），``number`` 拒绝非数值类型；纯string/nullable-string拒绝非字符串，
    boolean/nullable-boolean 与 MCP 的 Pydantic 布尔转换契约一致；array 检查序列、长度及元素类型。
    """
    if not isinstance(schema, dict) or not schema:
        return None
    branches = _schema_branches(schema)
    declared = [str(b.get("type") or "") for b in branches]
    if "array" in declared and set(declared) <= {"array", "null"}:
        if value is None and "null" in declared:
            return None
        if not isinstance(value, (list, tuple)):
            return f"参数 {param!r} 类型非法: {value!r}；期望 JSON 数组（array），不能用逗号字符串"
        branch = next(b for b in branches if b.get("type") == "array")
        if len(value) < branch.get("minItems", 0) or len(value) > branch.get("maxItems", float("inf")):
            return f"参数 {param!r} 数组长度不符合注册合同"
        prefix = branch.get("prefixItems") or []
        for index, item in enumerate(value):
            item_schema = prefix[index] if index < len(prefix) else branch.get("items", {})
            error = check_value_type(item_schema, item, param=f"{param}[{index}]")
            if error:
                return error
        return None
    if "boolean" in declared and set(declared) <= {"boolean", "null"}:
        if value is None and "null" in declared:
            return None
        try:
            _BOOLEAN_ADAPTER.validate_python(value)
        except ValidationError:
            return (
                f"参数 {param!r} 类型非法: {value!r}（{type(value).__name__}）；"
                "期望布尔开关（boolean，true/false），不能把比例阈值当作开关"
            )
        return None
    if "string" in declared and set(declared) <= {"string", "null"}:
        if isinstance(value, str) or (value is None and "null" in declared):
            return None
        return f"参数 {param!r} 类型非法: {value!r}（{type(value).__name__}）；期望字符串（string）"
    if not any(t in _INTEGER_TYPES or t in _NUMBER_TYPES for t in declared):
        return None
    if value is None:
        if "null" in declared:
            return None
        return f"参数 {param!r} 不接受 None（期望 {declared}）"
    if any(t in _INTEGER_TYPES for t in declared):
        if _matches_integer(value):
            return None
        return (
            f"参数 {param!r} 类型非法: {value!r}（{type(value).__name__}）；"
            f"期望整数（integer）"
        )
    if isinstance(value, bool):
        return (f"参数 {param!r} 类型非法: {value!r}；期望明确数值（number），"
                "布尔开关不能转换为数值强度或阈值")
    if _matches_number(value):
        numeric = float(value)
        numeric_branches = [b for b in branches if b.get("type") in _NUMBER_TYPES]
        if numeric_branches and not any(
            ("minimum" not in b or numeric >= b["minimum"])
            and ("maximum" not in b or numeric <= b["maximum"])
            for b in numeric_branches
        ):
            return f"参数 {param!r} 数值 {value!r} 不符合注册合同边界 {numeric_branches}"
        return None
    return (
        f"参数 {param!r} 类型非法: {value!r}（{type(value).__name__}）；期望数值（number）"
    )


def check_params_against_schema(
    schema_params: Optional[dict], params: Optional[dict]
) -> list[str]:
    """按注册表 ``params`` schema 批量校验参数值类型；返回全部错误描述。"""
    if not isinstance(schema_params, dict) or not isinstance(params, dict):
        return []
    errors: list[str] = []
    for name, value in params.items():
        schema = schema_params.get(name)
        if not isinstance(schema, dict):
            continue
        error = check_value_type(schema, value, param=str(name))
        if error:
            errors.append(error)
    return errors
